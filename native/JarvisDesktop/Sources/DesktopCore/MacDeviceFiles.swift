import CryptoKit
import Darwin
import Foundation

/// A file capability refers to a specific owner-selected file or new filename.
/// It never accepts a path from the node RPC.
public final class MacDeviceFile: @unchecked Sendable {
    public enum Mode: Equatable, Sendable { case read, create }
    public static let maximumBytes = 96 * 1024
    public let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    public let name: String
    public let mode: Mode
    private let parent: String
    private let directory: Int32
    private let original: stat?

    public init(url: URL, mode: Mode) throws {
        guard url.isFileURL else { throw MacDeviceFailure.unavailable }
        let name = url.lastPathComponent
        guard !name.isEmpty, name != ".", name != "..", name.utf8.count <= 255, !name.contains("/"),
              !name.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 }) else {
            throw MacDeviceFailure.unavailable
        }
        let chosenParent = url.deletingLastPathComponent().path
        guard let resolved = realpath(chosenParent, nil) else { throw MacDeviceFailure.targetChanged }
        let parent = String(cString: resolved)
        free(resolved)
        guard let directory = try? BundledRuntimePath.openDirectory(parent) else { throw MacDeviceFailure.targetChanged }
        do {
            var custody = stat()
            guard fstat(directory, &custody) == 0, custody.st_uid == getuid(), custody.st_mode & 0o022 == 0
            else { throw MacDeviceFailure.unavailable }
            var info = stat()
            let found = fstatat(directory, name, &info, AT_SYMLINK_NOFOLLOW)
            switch mode {
            case .read:
                guard found == 0, Self.isOwnedRegular(info) else { throw MacDeviceFailure.unavailable }
                guard info.st_size > 0 else { throw MacDeviceFailure.unavailable }
                guard info.st_size <= Self.maximumBytes else { throw MacDeviceFailure.oversized }
                original = info
            case .create:
                guard found != 0, errno == ENOENT else { throw MacDeviceFailure.contentChanged }
                original = nil
            }
        } catch {
            Darwin.close(directory)
            throw error
        }
        self.name = name; self.mode = mode; self.directory = directory; self.parent = parent
    }

    deinit { Darwin.close(directory) }

    public static func digest(_ bytes: Data) -> String {
        SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
    }

    private static func isOwnedRegular(_ info: stat) -> Bool {
        (info.st_mode & S_IFMT) == S_IFREG && info.st_uid == getuid() && info.st_nlink == 1
    }

    private static func sameFile(_ left: stat, _ right: stat) -> Bool {
        left.st_dev == right.st_dev && left.st_ino == right.st_ino && left.st_mode == right.st_mode
            && left.st_size == right.st_size && left.st_nlink == right.st_nlink
            && left.st_mtimespec.tv_sec == right.st_mtimespec.tv_sec && left.st_mtimespec.tv_nsec == right.st_mtimespec.tv_nsec
            && left.st_ctimespec.tv_sec == right.st_ctimespec.tv_sec && left.st_ctimespec.tv_nsec == right.st_ctimespec.tv_nsec
    }

    private func checkParent() throws {
        guard let currentDirectory = try? BundledRuntimePath.openDirectory(parent) else { throw MacDeviceFailure.targetChanged }
        defer { Darwin.close(currentDirectory) }
        var current = stat(), opened = stat()
        guard fstat(currentDirectory, &current) == 0, current.st_uid == getuid(), current.st_mode & 0o022 == 0,
              fstat(directory, &opened) == 0, current.st_dev == opened.st_dev, current.st_ino == opened.st_ino
        else { throw MacDeviceFailure.targetChanged }
    }

    public func read() throws -> Data {
        guard mode == .read, let original else { throw MacDeviceFailure.targetChanged }
        try checkParent()
        let fd = openat(directory, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        guard fd >= 0 else { throw MacDeviceFailure.contentChanged }
        defer { Darwin.close(fd) }
        var current = stat()
        guard fstat(fd, &current) == 0, Self.sameFile(original, current) else { throw MacDeviceFailure.contentChanged }
        var data = Data(count: Int(original.st_size) + 1)
        let count = data.withUnsafeMutableBytes { buffer in
            pread(fd, buffer.baseAddress, buffer.count, 0)
        }
        var named = stat()
        guard count == Int(original.st_size), fstat(fd, &current) == 0,
              Self.sameFile(original, current), fstatat(directory, name, &named, AT_SYMLINK_NOFOLLOW) == 0,
              Self.sameFile(original, named) else { throw MacDeviceFailure.contentChanged }
        try checkParent()
        return Data(data.prefix(count))
    }

    public func create(_ bytes: Data, sha256: String) throws {
        guard mode == .create else { throw MacDeviceFailure.targetChanged }
        guard !bytes.isEmpty else { throw MacDeviceFailure.unavailable }
        guard bytes.count <= Self.maximumBytes else { throw MacDeviceFailure.oversized }
        try publish(bytes, sha256: sha256)
    }

    public func createSpeechWAV(_ bytes: Data, sha256: String) throws {
        guard mode == .create else { throw MacDeviceFailure.targetChanged }
        try LocalSpeechWAV.validate(bytes)
        try publish(bytes, sha256: sha256)
    }

    private func publish(_ bytes: Data, sha256: String) throws {
        guard Self.digest(bytes) == sha256 else { throw MacDeviceFailure.contentChanged }
        try checkParent()
        let staging = ".jarvis-transfer-" + UUID().uuidString.lowercased()
        let fd = openat(directory, staging, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, mode_t(0o600))
        guard fd >= 0 else { throw MacDeviceFailure.unavailable }
        var published = false
        defer {
            if !published, sameEntry(fd, staging) { _ = unlinkat(directory, staging, 0) }
            Darwin.close(fd)
        }
        let written = bytes.withUnsafeBytes { buffer -> Bool in
            guard let base = buffer.baseAddress else { return false }
            var offset = 0
            while offset < buffer.count {
                let count = Darwin.write(fd, base.advanced(by: offset), min(65_536, buffer.count - offset))
                guard count > 0 else { return false }
                offset += count
            }
            return true
        }
        guard written, fsync(fd) == 0 else { throw MacDeviceFailure.unavailable }
        try checkParent()
        guard sameEntry(fd, staging) else { throw MacDeviceFailure.contentChanged }
        // Atomically publish all bytes without replacing a preexisting file.
        guard renameatx_np(directory, staging, directory, name, UInt32(RENAME_EXCL)) == 0 else {
            throw MacDeviceFailure.contentChanged
        }
        published = true
        guard fsync(directory) == 0, sameEntry(fd, name), (try? checkParent()) != nil
        else { throw MacDeviceFailure.deliveryUnconfirmed }
    }

    private func sameEntry(_ fd: Int32, _ name: String) -> Bool {
        var opened = stat(), named = stat()
        return fstat(fd, &opened) == 0 && fstatat(directory, name, &named, AT_SYMLINK_NOFOLLOW) == 0
            && Self.sameFile(opened, named)
    }
}
