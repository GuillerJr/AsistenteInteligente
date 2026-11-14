import Foundation

public enum WebSearchProvider: String, Equatable, Sendable {
    case parallel = "parallel-free"
    case tavily

    public var title: String {
        switch self {
        case .parallel: "Parallel Search"
        case .tavily: "Tavily"
        }
    }
}

public struct WebSearchReview: Equatable, Sendable {
    public static let toolName = "web_search"
    public let query: String
    public let limit: Int
    public var provider: WebSearchProvider { .parallel }
    public var destination: String { "https://mcp.parallel.ai/mcp" }

    public init?(argumentsJSON: String, source: SessionScope) {
        guard !source.temporary, argumentsJSON.utf8.count <= 4096,
              let fields = (try? JSONDecoder().decode(RPCValue.self,
                  from: Data(argumentsJSON.utf8)))?.object,
              Set(fields.keys).isSubset(of: ["query", "limit"]),
              let query = fields["query"]?.string,
              validWebSearchText(query, limit: 400) else { return nil }
        if let supplied = fields["limit"] {
            guard let limit = supplied.integer, (1...8).contains(limit) else { return nil }
            self.limit = limit
        } else {
            limit = 5
        }
        self.query = query
    }
}

public struct WebSearchReceipt: Equatable, Sendable {
    public struct Source: Identifiable, Equatable, Sendable {
        public var id: Int { rank }
        public let rank: Int
        public let title: String
        public let domain: String
        public let url: URL
        public let snippet: String

        fileprivate init?(_ row: RPCValue) {
            guard let fields = row.object, Set(fields.keys) == ["rank", "title", "url", "snippet"],
                  let rank = row["rank"].integer, (1...8).contains(rank),
                  let title = row["title"].string, validWebSearchText(title, limit: 160),
                  let rawURL = row["url"].string, rawURL.utf8.count <= 768,
                  let domain = ReviewedPublicHTTPSURL.authority(rawURL, permitsQuery: true),
                  let url = URL(string: rawURL), url.absoluteString == rawURL,
                  let snippet = row["snippet"].string,
                  snippet.isEmpty || validWebSearchText(snippet, limit: 384) else { return nil }
            self.rank = rank
            self.title = title
            self.domain = domain
            self.url = url
            self.snippet = snippet
        }
    }

    public let provider: WebSearchProvider
    public let sources: [Source]

    public init?(_ receipt: ActionReceipt) {
        guard receipt.toolName == WebSearchReview.toolName, receipt.succeeded, !receipt.verified,
              !receipt.outputTruncated, receipt.output.utf8.count <= 16_384,
              let response = try? JSONDecoder().decode(RPCValue.self, from: Data(receipt.output.utf8)),
              let fields = response.object,
              Set(fields.keys) == ["provider", "results", "source_status", "permits_replay"],
              let providerName = response["provider"].string,
              let provider = WebSearchProvider(rawValue: providerName),
              response["source_status"] == .string("external_unverified"),
              response["permits_replay"] == .bool(false),
              let rows = response["results"].array, rows.count <= 8 else { return nil }
        var sources: [Source] = []
        var seenURLs: Set<URL> = []
        for row in rows {
            guard let source = Source(row), source.rank > (sources.last?.rank ?? 0),
                  seenURLs.insert(source.url).inserted else { return nil }
            sources.append(source)
        }
        self.provider = provider
        self.sources = sources
    }
}

private func validWebSearchText(_ text: String, limit: Int) -> Bool {
    !text.isEmpty && text.utf8.count <= limit && text == text.trimmingCharacters(in: .whitespacesAndNewlines)
        && !text.unicodeScalars.contains {
            switch $0.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator, .surrogate: true
            default: false
            }
        }
}
