import DesktopCore
import SwiftUI

struct ReceiptListView: View {
    let receipts: [ActionReceipt]

    var body: some View {
        DisclosureGroup("Recibos de herramientas (\(receipts.count))") {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(receipts) { receipt in
                        VStack(alignment: .leading, spacing: 6) {
                            Label(receipt.label, systemImage: receipt.unknown ? "questionmark.circle" : receipt.verified ? "checkmark.seal" : "doc.text")
                                .font(.callout.weight(.semibold))
                            Text(receipt.toolName).font(.caption).foregroundStyle(.secondary)
                            if let search = WebSearchReceipt(receipt) {
                                WebSearchReceiptDetails(receipt: search)
                            } else if !receipt.output.isEmpty {
                                if receipt.outputTruncated {
                                    Text("Vista parcial del resultado").font(.caption2).foregroundStyle(.secondary)
                                }
                                Text(receipt.output).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                            }
                            if receipt.error != nil {
                                Text("La herramienta no confirmó un resultado satisfactorio.")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }.frame(maxWidth: .infinity, alignment: .leading)
                    }
                }.padding(.vertical, 8)
            }.frame(maxHeight: 180)
        }.font(.caption)
    }
}

private struct WebSearchReceiptDetails: View {
    let receipt: WebSearchReceipt

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Fuentes externas sin verificar · \(receipt.provider.title)").foregroundStyle(.secondary)
            if receipt.sources.isEmpty { Text("No se encontraron fuentes en esta búsqueda.") }
            ForEach(receipt.sources) { source in
                VStack(alignment: .leading, spacing: 3) {
                    Link(destination: source.url) {
                        Label {
                            Text(verbatim: "\(source.rank). \(source.title)")
                        } icon: {
                            Image(systemName: "arrow.up.right.square")
                        }
                    }
                    .accessibilityLabel("Abrir \(source.title) en \(source.domain)")
                    Text(verbatim: source.domain).font(.caption2).foregroundStyle(.secondary)
                    if !source.snippet.isEmpty {
                        Text(verbatim: source.snippet).textSelection(.enabled)
                    }
                }.accessibilityElement(children: .contain)
            }
        }
    }
}
