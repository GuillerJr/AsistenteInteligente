import AppKit
import AVFoundation
import DesktopCore
import Foundation
import ImageIO
import PDFKit
import SwiftUI
import Darwin
import UniformTypeIdentifiers

/// Only a path explicitly selected in the native picker reaches this reader.
/// Reject private names before opening; no recursive enumeration or temp files.
enum SelectedMediaFile {
    static func read(_ url: URL) throws -> Data {
        guard MediaFilePolicy.selectablePath(url), MediaFilePolicy.selectablePath(url.resolvingSymlinksInPath()) else { throw RPCFailure.configuration }
        // A FIFO/device must be rejected by fstat without blocking the app
        // during open. O_NONBLOCK does not alter regular-file reads.
        let fd = open(url.path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)
        guard fd >= 0 else { throw RPCFailure.unavailable }
        defer { Darwin.close(fd) }
        var before = stat()
        guard fstat(fd, &before) == 0, before.st_mode & S_IFMT == S_IFREG,
              before.st_nlink == 1, before.st_uid == getuid(), before.st_size > 0,
              before.st_size <= 16 * 1024 * 1024 else { throw RPCFailure.oversized }
        var result = Data(count: Int(before.st_size))
        let expected = result.count
        let count = result.withUnsafeMutableBytes { buffer -> Int in
            guard let base = buffer.baseAddress else { return -1 }
            var offset = 0
            var interruptions = 0
            while offset < expected {
                let amount = Darwin.read(fd, base.advanced(by: offset), expected - offset)
                if amount < 0, errno == EINTR, interruptions < 8 { interruptions += 1; continue }
                if amount <= 0 { return -1 }; offset += amount
            }
            return offset
        }
        var after = stat()
        guard count == expected, fstat(fd, &after) == 0, before.st_dev == after.st_dev,
              before.st_ino == after.st_ino, before.st_size == after.st_size,
              before.st_mtimespec.tv_sec == after.st_mtimespec.tv_sec,
              before.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec,
              before.st_ctimespec.tv_sec == after.st_ctimespec.tv_sec,
              before.st_ctimespec.tv_nsec == after.st_ctimespec.tv_nsec else { throw RPCFailure.invalidResponse }
        return result
    }
}

enum NativeMediaPreviewPolicy {
    static func image(width: Int, height: Int, count: Int) -> Bool {
        (1...10000).contains(count) && width > 0 && height > 0 && width <= 40000000 && height <= 40000000
            && Int64(width) * Int64(height) <= 40000000
    }
    static func page(_ box: CGRect) -> Bool {
        box.origin.x.isFinite && box.origin.y.isFinite && box.width.isFinite && box.height.isFinite
            && box.width > 0 && box.height > 0 && box.width <= 20000 && box.height <= 20000
    }
}

struct AttachmentComposerView: View {
    @Bindable var store: ChatStore
    @State private var pickerError: String?
    private var showsSelectedAttachments: Bool {
        guard let scope = store.selected?.scope else { return false }
        return store.attachments.scope == scope
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Button("Adjuntar…", systemImage: "paperclip") { choose() }
                    .disabled(!store.canChangeSession || !store.connected || store.attachments.busy)
                if store.attachments.busy { ProgressView().controlSize(.small) }
                Spacer()
                Button("Actualizar adjuntos") { Task { await store.attachments.refresh() } }
                    .disabled(store.busy || store.attachments.busy || !showsSelectedAttachments)
                Button("Autorizar transcripción local") {
                    Task {
                        let result = await MacLocalFileTranscriber.requestSpeechPermission()
                        pickerError = result == .authorized ? "Reconocimiento local autorizado. Este permiso no activa el micrófono." : "No se autorizó el reconocimiento local de archivos."
                    }
                }.help("Permiso de reconocimiento de voz para archivos; no solicita el micrófono")
            }.font(.caption)
            if showsSelectedAttachments, !store.attachments.attachments.isEmpty {
                ScrollView(.horizontal) {
                    HStack {
                        ForEach(store.attachments.attachments.filter { !$0.revoked }) { file in
                            HStack {
                                Toggle(file.name, isOn: Binding(get: { store.attachments.selectedIDs.contains(file.id) }, set: { _ in store.attachments.toggle(file) }))
                                    .toggleStyle(.button).help("\(file.bytes) bytes · \(file.sha256)")
                                if let url = file.sourceURL {
                                    Label("PDF web", systemImage: "globe")
                                        .font(.caption2).foregroundStyle(.secondary)
                                        .help(url)
                                } else if file.source == LocalSpeechReview.attachmentSource {
                                    Label("Voz local", systemImage: "waveform").font(.caption2).foregroundStyle(.secondary)
                                }
                                Button("Vista previa", systemImage: "eye") { Task { await store.attachments.openPreview(file) } }.labelStyle(.iconOnly)
                                Button("Retirar", systemImage: "xmark.circle") { Task { await store.attachments.revoke(file) } }.labelStyle(.iconOnly)
                            }.padding(6).background(.quaternary, in: .rect(cornerRadius: 8))
                        }
                    }
                }.disabled(store.attachments.busy || store.activeRunID != nil || store.talk.isActive)
                Text("Selecciona hasta ocho adjuntos. Su análisis requiere aprobación; el contenido externo no autoriza herramientas.")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            if let issue = pickerError ?? (showsSelectedAttachments ? store.attachments.errorMessage : nil) {
                Text(issue).font(.caption).foregroundStyle(.secondary)
            }
        }
        .task(id: store.mcpSelectionKey) {
            await store.attachments.setContext(scope: store.selected?.scope, revision: store.mcpSelectionKey)
        }
        .sheet(item: Binding(get: { showsSelectedAttachments ? store.attachments.preview : nil },
                             set: { store.attachments.preview = $0 })) { preview in
            MediaPreviewView(preview: preview) {
                store.selected?.scope == preview.attachment.scope && store.attachments.preview?.id == preview.id
                    && store.runtime.isActive && !store.isShuttingDown
            }
        }
    }
    private func choose() {
        guard store.canChangeSession, let scope = store.selected?.scope else { return }
        let panel = NSOpenPanel()
        panel.title = "Adjuntar documentos o medios"; panel.prompt = "Revisar archivo"
        panel.canChooseDirectories = false; panel.canChooseFiles = true; panel.resolvesAliases = false
        panel.allowsMultipleSelection = false
        if let path = store.access.workspacePath { panel.directoryURL = URL(fileURLWithPath: path, isDirectory: true) }
        guard panel.runModal() == .OK, let url = panel.url, store.selected?.scope == scope else { return }
        do {
            let data = try SelectedMediaFile.read(url)
            Task { guard store.selected?.scope == scope else { return }; await store.attachments.importData(data, name: url.lastPathComponent) }
        } catch { pickerError = "No se pudo abrir este archivo regular o no cumple el límite de 16 MiB. No se importó contenido." }
    }
}

struct MediaPreviewView: View {
    let preview: MediaPreview
    let maySave: () -> Bool
    @Environment(\.dismiss) private var dismiss
    @State private var playback = MediaPlayback()
    @State private var picture: NSImage?
    @State private var text: String?
    @State private var metadata: MediaPreviewMetadata?
    @State private var exportMessage: String?
    private var localSpeech: Bool {
        preview.attachment.source == LocalSpeechReview.attachmentSource
            && preview.attachment.mime == "audio/wav" && preview.attachment.kind == "audio"
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(preview.attachment.name).font(.headline)
                Spacer()
                if localSpeech {
                    Button("Guardar WAV…", systemImage: "square.and.arrow.down") { saveSpeech() }
                        .disabled(metadata?.isDerived != false || !maySave())
                }
                Button("Cerrar") { dismiss() }
            }
            Text("Original · \(preview.attachment.mime) · \(preview.attachment.bytes) bytes\nSHA-256: \(preview.attachment.sha256)")
                .font(.caption.monospaced()).textSelection(.enabled)
            if let url = preview.attachment.sourceURL {
                Text(verbatim: url).font(.caption).textSelection(.enabled)
                    .accessibilityLabel("Origen de la descarga \(url)")
            }
            if let metadata, metadata.isDerived {
                Text("Reproducción local derivada · \(metadata.playbackMIME) · \(metadata.playbackBytes) bytes\nSHA-256: \(metadata.playbackSHA256)")
                    .font(.caption.monospaced()).textSelection(.enabled)
            }
            Text(localSpeech ? "Audio generado con una voz instalada de macOS."
                             : "Vista local en memoria. El contenido sigue siendo externo y no se ejecuta.")
                .font(.caption).foregroundStyle(.secondary)
            if let exportMessage { Text(exportMessage).font(.caption).foregroundStyle(.secondary) }
            if let picture { Image(nsImage: picture).resizable().scaledToFit().frame(maxWidth: 600, maxHeight: 400) }
            if let text { ScrollView { Text(text).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }.frame(height: 280) }
            if ["audio", "video"].contains(preview.attachment.kind) {
                Picker("Salida local", selection: Binding(get: { playback.selectedOutputID ?? "" }, set: { playback.selectOutput($0.isEmpty ? nil : $0) })) {
                    Text("Predeterminada del sistema").tag("")
                    ForEach(playback.availableOutputs) { device in Text(device.name).tag(device.id) }
                    if let selected = playback.selectedOutputID, !playback.availableOutputs.contains(where: { $0.id == selected }) {
                        Text("Salida ya no disponible").tag(selected)
                    }
                }
                Text("Sólo salidas locales conectadas. Esta elección afecta a este reproductor y no cambia la salida del Mac.")
                    .font(.caption).foregroundStyle(.secondary)
                if let player = playback.player {
                    MemoryMediaPlayerView(player: player).frame(height: preview.attachment.kind == "video" ? 280 : 64)
                }
                if let issue = playback.issue { Text(issue).foregroundStyle(.secondary) }
            }
            if picture == nil && text == nil && !["audio", "video"].contains(preview.attachment.kind) {
                Text("Para extraer páginas, tablas o texto, selecciona el archivo y solicita su análisis en el chat.")
            }
        }.padding(20).frame(minWidth: 600, minHeight: 220)
        .onAppear { prepare() }.onDisappear { playback.stop(); picture = nil; text = nil }
    }
    private func saveSpeech() {
        guard localSpeech, metadata?.isDerived == false, maySave() else { return }
        let panel = NSSavePanel()
        panel.prompt = "Guardar WAV"
        panel.nameFieldStringValue = preview.attachment.name
        panel.allowedContentTypes = [.wav]
        panel.message = "Elige un nombre nuevo para guardar este audio."
        guard panel.runModal() == .OK, let url = panel.url, maySave() else { return }
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        do {
            guard MediaFilePolicy.selectablePath(url), MediaFilePolicy.selectablePath(url.resolvingSymlinksInPath()),
                  url.pathExtension.lowercased() == "wav" else { throw MacDeviceFailure.unavailable }
            let destination = try MacDeviceFile(url: url, mode: .create)
            try destination.createSpeechWAV(preview.data, sha256: preview.attachment.sha256)
            exportMessage = "Archivo guardado como «\(destination.name)»."
        } catch MacDeviceFailure.deliveryUnconfirmed {
            exportMessage = "El guardado quedó sin confirmar. Comprueba el destino elegido."
        } catch {
            exportMessage = "No se pudo guardar el audio. Elige un nombre nuevo en otra carpeta."
        }
    }
    private func prepare() {
        do { metadata = try MediaPreviewMetadata(preview) }
        catch { text = "La identidad de los bytes no coincide con este adjunto. No se abrió la vista previa."; return }
        if preview.attachment.kind == "image" {
            guard let source = CGImageSourceCreateWithData(preview.data as CFData, [kCGImageSourceShouldCache: false] as CFDictionary),
                  let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any],
                  let width = (properties[kCGImagePropertyPixelWidth as String] as? NSNumber)?.intValue,
                  let height = (properties[kCGImagePropertyPixelHeight as String] as? NSNumber)?.intValue,
                  NativeMediaPreviewPolicy.image(width: width, height: height, count: CGImageSourceGetCount(source)),
                  let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true,
                    kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: 1200] as CFDictionary) else {
                text = "La imagen no admite una vista previa dentro de los límites locales."; return
            }
            picture = NSImage(cgImage: image, size: .zero)
        } else if preview.attachment.kind == "pdf", let document = PDFDocument(data: preview.data), !document.isLocked,
                  let page = document.page(at: 0), NativeMediaPreviewPolicy.page(page.bounds(for: .mediaBox)) {
            picture = page.thumbnail(of: NSSize(width: 900, height: 1000), for: .mediaBox)
            text = "Vista de la primera página; el análisis puede recorrer las páginas restantes con citas."
        } else if preview.attachment.mime.hasPrefix("text/") || preview.attachment.mime == "application/json" {
            text = String(data: preview.data.prefix(49152), encoding: .utf8).map { String($0.prefix(16000)) }
        } else if ["audio", "video"].contains(preview.attachment.kind) { playback.prepare(preview) }
    }
}

import AVKit
private struct MemoryMediaPlayerView: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVPlayerView { let view = AVPlayerView(); view.player = player; view.controlsStyle = .inline; view.showsSharingServiceButton = false; return view }
    func updateNSView(_ view: AVPlayerView, context: Context) { view.player = player }
    static func dismantleNSView(_ view: AVPlayerView, coordinator: ()) { view.player?.pause(); view.player = nil }
}
