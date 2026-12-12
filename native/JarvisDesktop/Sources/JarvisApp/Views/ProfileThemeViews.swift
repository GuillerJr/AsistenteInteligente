import DesktopCore
import SwiftUI

private struct ProfilePaletteKey: EnvironmentKey {
    static let defaultValue: ProfileThemePalette? = nil
}

extension EnvironmentValues {
    var profilePalette: ProfileThemePalette? {
        get { self[ProfilePaletteKey.self] }
        set { self[ProfilePaletteKey.self] = newValue }
    }
}

extension ProfileThemePalette {
    func color(_ role: Role) -> Color {
        let channels = rgb(role)
        return Color(.sRGB, red: Double((channels >> 16) & 255) / 255,
                     green: Double((channels >> 8) & 255) / 255, blue: Double(channels & 255) / 255)
    }
}

private extension ProfileThemeFont {
    var design: Font.Design {
        switch self {
        case .system: .default
        case .rounded: .rounded
        case .serif: .serif
        }
    }
}

@MainActor struct ProfileAppearance: ViewModifier {
    let access: AccessStore
    let enabled: Bool
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.scenePhase) private var scenePhase

    private var colorSchemeOverride: ColorScheme? {
        switch access.profileTheme?.mode {
        case .light: .light
        case .dark: .dark
        default: nil
        }
    }

    func body(content: Content) -> some View {
        let status = enabled ? access.profileTheme : nil
        let palette = status?.active?.palette(mode: status?.mode ?? .system,
                                              systemIsDark: colorScheme == .dark)
        let shouldRefresh = enabled && scenePhase == .active
        content
            .environment(\.profilePalette, palette)
            .preferredColorScheme(enabled ? colorSchemeOverride : nil)
            .tint(palette?.color(.accent))
            .fontDesign(status?.active?.font.design)
            .task(id: shouldRefresh) {
                guard shouldRefresh else { return }
                while !Task.isCancelled {
                    await access.refreshProfileTheme()
                    do { try await Task.sleep(for: .seconds(8)) }
                    catch { return }
                }
            }
    }
}

struct ProfileThemePanel: ViewModifier {
    let cornerRadius: CGFloat
    @Environment(\.profilePalette) private var palette

    @ViewBuilder func body(content: Content) -> some View {
        if let palette {
            content
                .foregroundStyle(palette.color(.surfaceForeground))
                .background(palette.color(.surface), in: .rect(cornerRadius: cornerRadius))
                .overlay {
                    RoundedRectangle(cornerRadius: cornerRadius).strokeBorder(palette.color(.border))
                        .allowsHitTesting(false)
                }
        } else {
            content.background(.quaternary, in: .rect(cornerRadius: cornerRadius))
        }
    }
}

struct ProfileThemeAccentLabel: ViewModifier {
    @Environment(\.profilePalette) private var palette

    @ViewBuilder func body(content: Content) -> some View {
        if let palette { content.foregroundStyle(palette.color(.accentForeground)) }
        else { content }
    }
}

struct ProfileThemeApprovalDetails: View {
    let preview: ProfileThemeReview.Preview

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let theme = preview.definition {
                Text(verbatim: theme.name).font(.headline)
                Text(verbatim: theme.description).font(.caption)
            } else {
                Text("Tema predeterminado de Jarvis").font(.headline)
            }
            if let id = preview.id {
                Text("Identificador \(id)").font(.caption.monospaced()).textSelection(.enabled)
            }
            if let mode = preview.mode {
                Text("Apariencia \(mode.title.lowercased())").font(.caption)
                Text("Tema actual: \(preview.previousName ?? "Predeterminado") · \(preview.previousMode.title)")
                    .font(.caption)
            } else {
                Text("El tema quedará guardado en este perfil y podrás aplicarlo en otra operación.")
                    .font(.caption)
            }
            if let theme = preview.definition {
                Text("Tipografía \(theme.font.title.lowercased())").font(.caption)
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) {
                        ProfilePaletteSample(title: "Modo claro", palette: theme.light)
                        ProfilePaletteSample(title: "Modo oscuro", palette: theme.dark)
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        ProfilePaletteSample(title: "Modo claro", palette: theme.light)
                        ProfilePaletteSample(title: "Modo oscuro", palette: theme.dark)
                    }
                }
                .fontDesign(theme.font.design)
                DisclosureGroup("Valores de la paleta") {
                    paletteValues("Modo claro", theme.light)
                    paletteValues("Modo oscuro", theme.dark)
                }.font(.caption)
            }
        }
        .accessibilityElement(children: .contain)
    }

    private func paletteValues(_ title: String, _ palette: ProfileThemePalette) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption.weight(.semibold))
            ForEach(ProfileThemePalette.Role.allCases, id: \.rawValue) { role in
                LabeledContent(role.title, value: palette.hex(role)).font(.caption.monospacedDigit())
            }
        }.padding(.vertical, 4)
    }
}

extension ProfileThemeReview.Preview {
    var approvalTitle: String {
        if action == .install { return apply ? "Importar y aplicar tema" : "Importar tema al perfil" }
        return id == nil ? "Restablecer el tema del perfil" : "Aplicar tema al perfil"
    }

    var approvalButtonTitle: String {
        if action == .install { return apply ? "Importar y aplicar" : "Importar tema" }
        return id == nil ? "Restablecer tema" : "Aplicar tema"
    }
}

private struct ProfilePaletteSample: View {
    let title: String
    let palette: ProfileThemePalette

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(palette.color(.foreground))
            Text("Conversación").font(.caption2).foregroundStyle(palette.color(.secondaryForeground))
            HStack(spacing: 6) {
                Text("Jarvis").foregroundStyle(palette.color(.surfaceForeground))
                Text("Enviar")
                    .foregroundStyle(palette.color(.accentForeground))
                    .padding(.horizontal, 5).padding(.vertical, 2)
                    .background(palette.color(.accent), in: .rect(cornerRadius: 4))
            }
            .font(.caption2)
            .padding(5)
            .background(palette.color(.surface), in: .rect(cornerRadius: 5))
        }
        .padding(8)
        .frame(minWidth: 136, maxWidth: .infinity, alignment: .leading)
        .background(palette.color(.background), in: .rect(cornerRadius: 8))
        .overlay {
            RoundedRectangle(cornerRadius: 8).strokeBorder(palette.color(.border)).allowsHitTesting(false)
        }
        .accessibilityLabel("Vista previa. \(title).")
    }
}

struct ProfileThemeSettingsSection: View {
    let status: ProfileThemeStatus?
    var access: AccessStore? = nil
    @State private var showImport = false
    @Environment(\.profilePalette) private var palette

    var body: some View {
        Section("Apariencia del perfil") {
            if let status {
                LabeledContent("Tema activo", value: status.active?.name ?? "Predeterminado")
                LabeledContent("Modo", value: status.mode.title)
                if let palette { ProfilePaletteSample(title: "Paleta activa", palette: palette) }
                if let access {
                    Button("Importar tema…") { showImport = true }
                        .disabled(status.themes.count >= 16)
                        .sheet(isPresented: $showImport) { ProfileThemeImportSheet(access: access) }
                }
                Text(status.themes.count >= 16 ? "Se alcanzó el límite de 16 temas de perfil." :
                     "También puedes pedir en el chat que cambie el tema o el modo de apariencia.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("Apariencia del perfil sin confirmar")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}
