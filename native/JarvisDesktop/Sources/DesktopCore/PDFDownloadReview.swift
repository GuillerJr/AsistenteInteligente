import Foundation

/// Review only the exact, canonical request approved by the service.
/// DNS and address pinning belong to the worker, never the review card.
public struct PDFDownloadReview: Equatable, Sendable {
    public static let toolName = "pdf"
    public static let attachmentSource = "public_pdf"
    public let url: String

    init?(arguments: [String: Any]) {
        guard arguments.count == 1, let url = arguments["url"] as? String else { return nil }
        self.init(url: url)
    }

    init?(url raw: String) {
        guard ReviewedPublicHTTPSURL.authority(raw) != nil else { return nil }
        self.url = raw
    }
}

enum ReviewedPublicHTTPSURL {
    private static let nonPublicSuffixes = [
        ".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa",
        ".onion", ".invalid", ".test", ".example",
    ]

    static func authority(_ raw: String, permitsQuery: Bool = false) -> String? {
        guard raw.utf8.count <= 2048, raw.hasPrefix("https://"),
              raw.utf8.allSatisfy({ (33...126).contains($0) }),
              !raw.contains("\\"),
              let parts = URLComponents(string: raw), parts.string == raw,
              parts.host != nil, parts.user == nil, parts.password == nil,
              parts.port == nil, permitsQuery || parts.query == nil, parts.fragment == nil,
              parts.percentEncodedPath.hasPrefix("/")
        else { return nil }
        let authority = String(raw.dropFirst(8).prefix { $0 != "/" })
        return isPublicAuthority(authority) ? authority : nil
    }

    private static func isPublicAuthority(_ authority: String) -> Bool {
        guard authority == authority.lowercased() else { return false }
        if authority.hasPrefix("["), authority.hasSuffix("]") {
            let address = String(authority.dropFirst().dropLast())
            return address.contains(":") && BrowserAutomationPolicy.publicAddress(address)
        }
        if authority.allSatisfy({ $0.isNumber || $0 == "." }) {
            return BrowserAutomationPolicy.publicAddress(authority)
        }
        // Browsers interpret a final numeric label as an IPv4 address, even in alternate spellings.
        guard let lastLabel = authority.split(separator: ".").last,
              lastLabel.range(of: #"\A(?:[0-9]+|0x[0-9a-f]*)\z"#,
                              options: .regularExpression) == nil else { return false }
        return authority.utf8.count <= 253
            && authority.contains(".")
            && !nonPublicSuffixes.contains { authority.hasSuffix($0) }
            && authority.range(of: #"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"#,
                               options: .regularExpression) != nil
    }
}
