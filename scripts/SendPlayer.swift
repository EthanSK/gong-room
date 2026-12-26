// Optional helper for the local Gong Room. Its parent sends approved WAVs over stdin.
// EOF shuts it down. It never listens on a network port or uses the mic. — GPT-6.3 Astra
import AVFoundation
import Foundation

struct Strike: Decodable {
    let file: String
    let cents: Int
    let volume: Float
}

final class SendPlayer: NSObject, AVAudioPlayerDelegate {
    private var ringing: [AVAudioPlayer] = []

    // Vary speed and pitch together. Change only the in-memory sample rate and
    // byte rate of the pack's fixed 48 kHz, 16-bit stereo PCM. — GPT-6.3 Astra
    func play(_ hit: Strike) -> Bool {
        guard (-30...30).contains(hit.cents), (0...1).contains(hit.volume),
              !hit.file.contains("/"), hit.file.hasSuffix(".wav"),
              var audio = try? Data(contentsOf: URL(fileURLWithPath: hit.file)),
              audio.count > 44, String(decoding: audio[8..<16], as: UTF8.self) == "WAVEfmt ",
              Array(audio[16..<28]) == [16,0,0,0,1,0,2,0,128,187,0,0],
              Array(audio[32..<36]) == [4,0,16,0] else { return false }
        let rate = UInt32((48000 * pow(2.0, Double(hit.cents) / 1200)).rounded())
        audio.replaceSubrange(24..<32, with: [rate.littleEndian, (4 * rate).littleEndian].withUnsafeBytes { Array($0) })
        guard let player = try? AVAudioPlayer(data: audio) else { return false }
        player.volume = hit.volume
        player.delegate = self
        guard player.play() else { return false }
        if hit.volume > 0 { GongDip.post(.dip) }
        ringing.removeAll { !$0.isPlaying }
        if ringing.count >= 8 { ringing.removeFirst().stop() }
        ringing.append(player)
        return true
    }

    func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        ringing.removeAll { $0 === player }
    }
}

@main
enum Main {
    static func main() {
        switch Array(CommandLine.arguments.dropFirst()) {
        case ["--status"]:
            print(GongDip.request(.status))
            return
        case ["--settings"]:
            var controls: [String: [String: Int]] = [:]
            let state = GongDip.request(.status, describe: { controls = $0 })
            if let data = try? JSONSerialization.data(withJSONObject: ["state": state, "controls": controls]) {
                print(String(decoding: data, as: UTF8.self))
            }
            return
        case ["--afplay-started"]:
            _ = GongDip.request(.dip)
            return
        case []: break
        default: exit(64)
        }
        let output = SendPlayer()
        GongDip.post(.status)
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
