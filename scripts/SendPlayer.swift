// Optional helper for the local Gong Room. With no arguments its parent sends approved WAVs
// over stdin, and EOF shuts it down. With --play it rings one gong and exits, for a send
// while the page is closed. It never listens on a network port or uses the mic.
// — GPT-6.3 Astra, Claude Opus 5.6
import Foundation

final class SendPlayer {
    private var ringing: [GongVoice] = []

    func play(_ hit: Strike) -> Bool {
        guard let voice = GongVoice(hit), voice.start(finished: { [weak self] _ in
            DispatchQueue.main.async { self?.ringing.removeAll { $0 === voice } }
        }) else { return false }
        if ringing.count >= 8 { ringing.removeFirst().stop() }
        ringing.append(voice)
        return true
    }
}

@main
enum Main {
    static func main() {
        let arguments = Array(CommandLine.arguments.dropFirst())
        switch arguments.first {
        case "--status" where arguments.count == 1:
            print(GongDip.status())
        case "--settings" where arguments.count == 1:
            var settings: [String: Any] = ["controls": [String: [String: Int]]()]
            let state = GongDip.status { controls, reason in
                settings["controls"] = controls
                settings["reason"] = reason
            }
            settings["state"] = state
            if let data = try? JSONSerialization.data(withJSONObject: settings) {
                print(String(decoding: data, as: UTF8.self))
            }
        case "--play" where arguments.count == 4 || arguments.count == 6:
            ringOnce(arguments)
        case nil:
            serve()
        default: exit(64)
        }
    }

    // Exit 69 promises that nothing played, so the send hook's launcher can use afplay
    // without ringing twice. — Claude Opus 5.6
    private static func ringOnce(_ arguments: [String]) {
        guard let cents = Int(arguments[2]), let volume = Float(arguments[3]) else { exit(69) }
        var hit = Strike(file: arguments[1], cents: cents, volume: volume)
        if arguments.count == 6 {
            guard let seconds = Double(arguments[4]), let fade = Double(arguments[5]) else { exit(69) }
            hit.seconds = seconds
            hit.fade = fade
        }
        guard let voice = GongVoice(hit) else { exit(69) }
        _ = voice.start(finished: { played in exit(played ? 0 : 69) })
        // The Mac reports a change of speakers on this loop.
        RunLoop.main.run()
    }

    private static func serve() {
        let output = SendPlayer()
        GongDip.announce()
        DispatchQueue.global(qos: .userInitiated).async {
            print("ready")
            fflush(stdout)
            while let line = readLine() {
                let hit = try? JSONDecoder().decode(Strike.self, from: Data(line.utf8))
                let played = DispatchQueue.main.sync { hit.map(output.play) ?? false }
                print(played ? "started" : "unavailable")
                fflush(stdout)
            }
            exit(0)
        }
        RunLoop.main.run()
    }
}
