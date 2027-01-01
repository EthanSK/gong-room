// A "dip" briefly makes space for a send gong in other audio. The playback
// host owns consent, timing, depth and recovery. This client never sets volume.
import Darwin
import Foundation

enum GongDip {
    static let endpoint = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/LumaBeat/playback.sock")
    // The host owns the defaults. Store only this user's overrides beside the player.
    static let preferences = Bundle.main.executableURL?.deletingLastPathComponent()
        .appendingPathComponent(".dip.json")

    // One gong's single chance to lower the music. It connects while the gong is still
    // silent, because the host checks the caller's signature on every new connection and
    // that can take longer than a dip stays useful. Nothing is asked until send, which
    // works once. A dropped connection means no dip, never a late one. — Claude Opus 5.6
    final class Cue {
        private let fd: Int32
        private var fields: [String: Any]
        private var spent = false

        init?(at path: String = endpoint.path, settings: URL? = preferences) {
            guard let fd = connection(to: path) else { return nil }
            self.fd = fd
            fields = ["v": 1, "op": "dip"]
            for (key, value) in overrides(from: settings) { fields[key] = value }
        }

        // The peak is how loud the gong's first sound is, from 0 to 1, after its own
        // volume. Hosts that don't know the field ignore it. — Claude Opus 5.6
        @discardableResult
        func send(peak: Float) -> String {
            guard !spent else { return "unavailable" }
            spent = true
            fields["peak"] = (Double(min(1, max(0, peak))) * 10_000).rounded() / 10_000
            return ask(fd, fields, by: DispatchTime.now().uptimeNanoseconds + 150_000_000)
        }

        deinit { close(fd) }
    }

    // Lets the host list this player before its first gong. — Claude Opus 5.6
    static func announce() {
        DispatchQueue.global(qos: .userInitiated).async { _ = status() }
    }

    static func status(at path: String = endpoint.path,
                       describe: (([String: [String: Int]], String?) -> Void)? = nil) -> String {
        let started = DispatchTime.now().uptimeNanoseconds
        guard let fd = connection(to: path) else { return "unavailable" }
        defer { close(fd) }
        return ask(fd, ["v": 1, "op": "status"], by: started + 150_000_000, describe: describe)
    }

    static func overrides(from url: URL?) -> [String: Int] {
        guard let url, let attrs = try? url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey]),
              attrs.isRegularFile == true, attrs.isSymbolicLink == false, (attrs.fileSize ?? 257) <= 256,
              let raw = try? Data(contentsOf: url),
              let values = try? JSONDecoder().decode([String: Int].self, from: raw) else { return [:] }
        return values.filter { ["db", "attackMs", "holdMs", "releaseMs"].contains($0.key) }
    }

    private static func connection(to addressPath: String) -> Int32? {
        var address = sockaddr_un()
        let path = addressPath.utf8CString
        guard path.count <= MemoryLayout.size(ofValue: address.sun_path) else { return nil }
        address.sun_family = sa_family_t(AF_UNIX)
        address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: path.map { UInt8(bitPattern: $0) }) }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return nil }
        var one: Int32 = 1
        guard fcntl(fd, F_SETFD, FD_CLOEXEC) != -1, fcntl(fd, F_SETFL, O_NONBLOCK) != -1,
              setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout.size(ofValue: one))) == 0
        else { close(fd); return nil }
        // If the local listen queue is full, skip this one instead of replaying a late hit.
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        var uid = uid_t.max, gid = gid_t.max
        guard connected == 0, getpeereid(fd, &uid, &gid) == 0, uid == getuid() else { close(fd); return nil }
        return fd
    }

    // Only the operation, the timing controls and the gong's own loudness cross the local
    // socket. Never disclose the selected sound, path, message, conversation, or even the
    // application text.
    private static func ask(_ fd: Int32, _ fields: [String: Any], by deadline: UInt64,
                            describe: (([String: [String: Int]], String?) -> Void)? = nil) -> String {
        guard var line = try? JSONSerialization.data(withJSONObject: fields) else { return "unavailable" }
        line.append(10)
        guard line.withUnsafeBytes({ send(fd, $0.baseAddress, $0.count, 0) }) == line.count
        else { return "unavailable" }
        var buffer = [UInt8](repeating: 0, count: 4096)
        var used = 0
        while used < buffer.count {
            let now = DispatchTime.now().uptimeNanoseconds
            guard now < deadline else { break }
            var watch = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
            guard poll(&watch, 1, Int32((deadline-now)/1_000_000)) > 0 else { break }
            let count = buffer.withUnsafeMutableBytes {
                recv(fd, $0.baseAddress!.advanced(by: used), $0.count-used, 0)
            }
            guard count > 0 else { break }
            used += count
            if let end = buffer[..<used].firstIndex(of: 10) {
                struct Reply: Decodable {
                    let v: Int
                    let state: String
                    let reason: String?
                    let controls: [String: [String: Int]]?
                }
                guard let reply = try? JSONDecoder().decode(Reply.self, from: Data(buffer[..<end])),
                      reply.v == 1, ["off","ready","busy","dipping","idle","denied","approval",
                                      "connecting","unavailable","invalid"].contains(reply.state)
                else { break }
                // Keep the host's diagnostic for a silent check, even if the
                // caller cannot change timing. A failed dip never retries the gong.
                describe?(reply.controls ?? [:], reply.reason)
                return reply.state
            }
        }
        return "unavailable"
    }
}
