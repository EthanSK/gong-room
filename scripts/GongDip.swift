// A "dip" briefly makes space for a send gong in other audio. The playback
// host owns consent, timing, depth and recovery. This client never sets volume.
import Darwin
import Foundation

enum GongDip {
    enum Message: String { case status, dip }
    static let endpoint = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/LumaBeat/playback.sock")
    // The host owns the defaults. Store only this user's overrides beside the player.
    static let preferences = Bundle.main.executableURL?.deletingLastPathComponent()
        .appendingPathComponent(".dip.json")

    static func overrides(from url: URL?) -> [String: Int] {
        guard let url, let attrs = try? url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey]),
              attrs.isRegularFile == true, attrs.isSymbolicLink == false, (attrs.fileSize ?? 257) <= 256,
              let raw = try? Data(contentsOf: url),
              let values = try? JSONDecoder().decode([String: Int].self, from: raw) else { return [:] }
        return values.filter { ["db", "attackMs", "holdMs", "releaseMs"].contains($0.key) }
    }

    static func post(_ op: Message) {
        let start = DispatchTime.now().uptimeNanoseconds
        DispatchQueue.global(qos: .userInitiated).async {
            _ = request(op, started: start)
        }
    }

    // Only the operation and timing controls cross the local socket. Never disclose the
    // selected sound, path, message, conversation, or even the application text.
    static func request(_ op: Message, at addressPath: String = endpoint.path,
                        started: UInt64 = DispatchTime.now().uptimeNanoseconds,
                        settings: URL? = preferences,
                        describe: (([String: [String: Int]]) -> Void)? = nil) -> String {
        let deadline = started + 150_000_000
        var fields: [String: Any] = ["v": 1, "op": op.rawValue]
        if op == .dip { for (key, value) in overrides(from: settings) { fields[key] = value } }
        guard var line = try? JSONSerialization.data(withJSONObject: fields) else { return "unavailable" }
        line.append(10)
        var address = sockaddr_un()
        let path = addressPath.utf8CString
        guard path.count <= MemoryLayout.size(ofValue: address.sun_path) else { return "unavailable" }
        address.sun_family = sa_family_t(AF_UNIX)
        address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: path.map { UInt8(bitPattern: $0) }) }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return "unavailable" }
        defer { close(fd) }
        var one: Int32 = 1
        guard fcntl(fd, F_SETFL, O_NONBLOCK) != -1,
              setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout.size(ofValue: one))) == 0
        else { return "unavailable" }
        // If the local listen queue is full, skip this one instead of replaying a late hit.
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        var uid = uid_t.max, gid = gid_t.max
        guard connected == 0, getpeereid(fd, &uid, &gid) == 0, uid == getuid(),
              DispatchTime.now().uptimeNanoseconds < started + 80_000_000 else { return "unavailable" }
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
                struct Reply: Decodable { let v: Int; let state: String; let controls: [String: [String: Int]]? }
                guard let reply = try? JSONDecoder().decode(Reply.self, from: Data(buffer[..<end])),
                      reply.v == 1, ["off","ready","busy","dipping","idle","denied","approval",
                                      "connecting","unavailable","invalid"].contains(reply.state)
                else { break }
                if let controls = reply.controls { describe?(controls) }
                return reply.state
            }
        }
        return "unavailable"
    }
}
