// Plays one send gong and notices the moment you could first hear it. Apple's simple
// player only says that a sound was asked for, which can be most of a second early. Here
// the samples are handed to the speaker one device buffer at a time, so the request to
// lower other music can leave with the first audible one. It plays this gong's own samples
// and never listens to the mic or another app. SendPlayer.swift owns the gongs that are
// ringing, and GongDip.swift talks to the playback host. — Claude Opus 5.6
import AudioToolbox
import CoreAudio
import Foundation

struct Strike: Decodable {
    let file: String
    let cents: Int
    let volume: Float
    // message_length.py stops a gong early for a shorter message. Without these it rings
    // in full. — Claude Opus 5.6
    var seconds: Double?
    var fade: Double?
}

final class GongVoice {
    // About 60 dB below full scale, after the gong's own volume. Quieter than this is the
    // hush before a strike, not the strike. — Claude Opus 5.6
    static let audible: Float = 0.001

    private let reel: UnsafeMutablePointer<Reel>
    private let pcm: UnsafeMutablePointer<Int16>
    private let reports: UnsafeMutablePointer<Report>
    private let wake: semaphore_t
    private let rate: Double
    private let host: String
    private let speaker: Speaker
    private let lock = NSLock()
    private var stopped = false
    private var playing = false
    private var read = 0

    // Vary speed and pitch together by playing the pack's fixed 48 kHz, 16-bit stereo PCM
    // at a slightly different rate. Read it all now so the audio thread never waits for a
    // file. — GPT-6.3 Astra, Claude Opus 5.6
    init?(_ hit: Strike, host: String = GongDip.endpoint.path, speaker: Speaker = Speaker()) {
        guard (-30...30).contains(hit.cents), (0...1).contains(hit.volume),
              !hit.file.contains("/"), hit.file.hasSuffix(".wav"),
              let audio = try? Data(contentsOf: URL(fileURLWithPath: hit.file)),
              audio.count > 44, String(decoding: audio[8..<16], as: UTF8.self) == "WAVEfmt ",
              Array(audio[16..<28]) == [16,0,0,0,1,0,2,0,128,187,0,0],
              Array(audio[32..<36]) == [4,0,16,0],
              let sound = Self.samples(in: audio) else { return nil }
        let seconds = hit.seconds ?? .infinity, fade = hit.fade ?? 0
        guard seconds > 0, fade >= 0 else { return nil }
        let frames = Int(min(Double(sound.count / 4), seconds * 48000))
        var wake = semaphore_t()
        guard semaphore_create(mach_task_self_, &wake, SYNC_POLICY_FIFO, 0) == KERN_SUCCESS else { return nil }
        self.wake = wake
        self.host = host
        self.speaker = speaker
        rate = (48000 * pow(2.0, Double(hit.cents) / 1200)).rounded()
        pcm = .allocate(capacity: sound.count / 2)
        audio.copyBytes(to: UnsafeMutableRawBufferPointer(start: pcm, count: sound.count), from: sound)
        reports = .allocate(capacity: Reel.capacity)
        reports.initialize(repeating: Report(), count: Reel.capacity)
        reel = .allocate(capacity: 1)
        reel.initialize(to: Reel(pcm: pcm, frames: frames, fade: Int(min(Double(frames), fade * 48000)),
                                 gain: hit.volume, audible: Self.audible,
                                 ticksPerFrame: AudioGetHostClockFrequency() / rate, wake: wake, reports: reports))
    }

    // Returns false only when the gong definitely can't play, so the caller can try
    // another way. A speaker that is slow to open still counts as playing, because trying
    // again would ring twice. finished gets the same answer once the gong has ended or
    // failed. — Claude Opus 5.6
    func start(finished: @escaping (Bool) -> Void) -> Bool {
        let opened = DispatchSemaphore(value: 0)
        let thread = Thread { [self] in
            ring(opened)
            finished(playing)
        }
        thread.qualityOfService = .userInteractive
        thread.start()
        return opened.wait(timeout: .now() + .milliseconds(300)) == .timedOut || playing
    }

    func stop() {
        lock.lock()
        stopped = true
        lock.unlock()
        semaphore_signal(wake)
    }

    private func ring(_ opened: DispatchSemaphore) {
        // A silent gong makes no space for itself.
        let cue = reel.pointee.gain > 0 ? GongDip.Cue(at: host) : nil
        guard let unit = open() else { opened.signal(); return }
        playing = speaker.start(unit) == noErr
        opened.signal()
        if playing {
            follow(cue)
            _ = speaker.stop(unit)
        }
        // The audio thread is finished with this gong only after its output is gone.
        AudioUnitUninitialize(unit)
        AudioComponentInstanceDispose(unit)
    }

    // Each gong has its own output, so one that is still ringing can't hide the start of
    // the next. The default output also follows the Mac when you switch speakers.
    // — Claude Opus 5.6
    private func open() -> AudioUnit? {
        var kind = AudioComponentDescription(componentType: kAudioUnitType_Output, componentSubType: speaker.kind,
                                             componentManufacturer: kAudioUnitManufacturer_Apple,
                                             componentFlags: 0, componentFlagsMask: 0)
        var made: AudioUnit?
        guard let part = AudioComponentFindNext(nil, &kind), AudioComponentInstanceNew(part, &made) == noErr,
              let unit = made else { return nil }
        speaker.prepare(unit)
        // A mono speaker, such as a headset during a call, would drop the right side.
        var device = AudioStreamBasicDescription()
        var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        let known = AudioUnitGetProperty(unit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, 0, &device, &size)
        let channels: UInt32 = known == noErr && device.mChannelsPerFrame == 1 ? 1 : 2
        var format = AudioStreamBasicDescription(
            mSampleRate: rate, mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagsNativeFloatPacked,
            mBytesPerPacket: 4 * channels, mFramesPerPacket: 1, mBytesPerFrame: 4 * channels,
            mChannelsPerFrame: channels, mBitsPerChannel: 32, mReserved: 0)
        var source = AURenderCallbackStruct(inputProc: Self.fill, inputProcRefCon: reel)
        var quality: UInt32 = 127
        // Some outputs have no quality setting. They still play.
        AudioUnitSetProperty(unit, kAudioUnitProperty_RenderQuality, kAudioUnitScope_Global, 0, &quality, 4)
        guard AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &format,
                                   UInt32(MemoryLayout<AudioStreamBasicDescription>.size)) == noErr,
              AudioUnitSetProperty(unit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &source,
                                   UInt32(MemoryLayout<AURenderCallbackStruct>.size)) == noErr,
              AudioUnitAddRenderNotify(unit, Self.cycle, reel) == noErr,
              AudioUnitInitialize(unit) == noErr else {
            AudioComponentInstanceDispose(unit)
            return nil
        }
        return unit
    }

    // Waits on this gong's own thread, sends the one dip, then waits for the last sample.
    // The dip leaves at the time the device gives for the first audible sample. The
    // speaker's own delay after that isn't added, because the music goes through it too.
    // — Claude Opus 5.6
    private func follow(_ cue: GongDip.Cue?) {
        // Longer than the gong, so a device that stops asking for sound can't hold on to it.
        let limit = Self.time(after: Double(reel.pointee.frames) / rate + 10)
        guard var latest = report(by: limit) else { return }
        if !latest.last {
            var peak = latest.peak
            // A device time this far ahead can't be a real buffer, so go straight away.
            let output = latest.time < Self.time(after: 0.5) ? latest.time : mach_absolute_time()
            // More of the first sound can be ready before it reaches the speaker.
            while !latest.last, let more = report(by: output) {
                latest = more
                peak = max(peak, more.peak)
            }
            // The host ignores a dip this old, and so should a Mac that has just woken up.
            if !isStopped, mach_absolute_time() < output + Self.ticks(0.25) { cue?.send(peak: peak) }
            while !latest.last {
                guard let more = report(by: limit) else { return }
                latest = more
            }
        }
        // Let the end of the tail leave the device before closing it.
        Thread.sleep(forTimeInterval: 0.3)
    }

    private var isStopped: Bool {
        lock.lock()
        defer { lock.unlock() }
        return stopped
    }

    // Each signal follows one finished report, so reading them in order needs no lock
    // that the audio thread could wait for. — Claude Opus 5.6
    private func report(by deadline: UInt64) -> Report? {
        var result = KERN_ABORTED
        while result == KERN_ABORTED {
            let now = mach_absolute_time()
            let left = deadline > now ? Double(deadline - now) / AudioGetHostClockFrequency() : 0
            let whole = left.rounded(.down)
            result = semaphore_timedwait(wake, mach_timespec_t(tv_sec: UInt32(whole),
                                                               tv_nsec: Int32((left - whole) * 999_999_999)))
        }
        guard result == KERN_SUCCESS, !isStopped, read < Reel.capacity else { return nil }
        defer { read += 1 }
        return reports[read]
    }

    private static func ticks(_ seconds: Double) -> UInt64 { UInt64(seconds * AudioGetHostClockFrequency()) }
    private static func time(after seconds: Double) -> UInt64 { mach_absolute_time() + ticks(seconds) }

    private static func samples(in audio: Data) -> Range<Int>? {
        var at = 36
        while at + 8 <= audio.count {
            let size = (0..<4).reduce(0) { $0 | Int(audio[at + 4 + $1]) << (8 * $1) }
            let start = at + 8
            if audio[at..<at + 4].elementsEqual("data".utf8) {
                let whole = (min(start + size, audio.count) - start) / 4 * 4
                return whole > 0 ? start..<start + whole : nil
            }
            at = start + size + size % 2
        }
        return nil
    }

    // The next two run on the audio thread. They only touch the Reel. — Claude Opus 5.6
    private static let cycle: AURenderCallback = { context, flags, time, _, _, _ in
        if flags.pointee.contains(.unitRenderAction_PreRender) {
            context.assumingMemoryBound(to: Reel.self).pointee
                .begin(time.pointee.mFlags.contains(.hostTimeValid) ? time.pointee.mHostTime : 0)
        }
        return noErr
    }
    private static let fill: AURenderCallback = { context, _, _, _, count, buffers in
        guard let buffer = buffers?.pointee.mBuffers, let out = buffer.mData else { return kAudio_ParamError }
        context.assumingMemoryBound(to: Reel.self).pointee
            .fill(out.assumingMemoryBound(to: Float.self), count: Int(count), mono: buffer.mNumberChannels == 1)
        return noErr
    }

    deinit {
        semaphore_destroy(mach_task_self_, wake)
        reel.deallocate()
        reports.deallocate()
        pcm.deallocate()
    }
}

// Where a gong plays. Tests use Apple's offline output, which makes no sound.
// — Claude Opus 5.6
struct Speaker {
    var kind = kAudioUnitSubType_DefaultOutput
    var prepare: (AudioUnit) -> Void = { _ in }
    var start: (AudioUnit) -> OSStatus = { AudioOutputUnitStart($0) }
    var stop: (AudioUnit) -> OSStatus = { AudioOutputUnitStop($0) }
}

// What the audio thread tells the gong's own thread.
private struct Report {
    var time: UInt64 = 0
    var peak: Float = 0
    var last = false
}

// Everything the audio thread may use. All of it is allocated before the first sample and
// belongs to that thread while the gong rings. It takes no lock, allocates nothing and
// reads no file. Signalling a kernel semaphore never waits. — Claude Opus 5.6
private struct Reel {
    static let capacity = 16
    let pcm: UnsafeMutablePointer<Int16>
    let frames: Int
    let fade: Int
    let gain: Float
    let audible: Float
    let ticksPerFrame: Double
    let wake: semaphore_t
    let reports: UnsafeMutablePointer<Report>
    private var next = 0
    private var posted = 0
    private var ended = false
    private var cycleStart = 0
    private var cycleTime: UInt64 = 0

    init(pcm: UnsafeMutablePointer<Int16>, frames: Int, fade: Int, gain: Float, audible: Float, ticksPerFrame: Double,
         wake: semaphore_t, reports: UnsafeMutablePointer<Report>) {
        self.pcm = pcm
        self.frames = frames
        self.fade = fade
        self.gain = gain
        self.audible = audible
        self.ticksPerFrame = ticksPerFrame
        self.wake = wake
        self.reports = reports
    }

    // The device says when this buffer's first sample goes out.
    mutating func begin(_ time: UInt64) {
        cycleStart = next
        cycleTime = time
    }

    mutating func fill(_ out: UnsafeMutablePointer<Float>, count: Int, mono: Bool) {
        let ready = min(count, frames - next)
        let full = gain / 32768
        var peak: Float = 0
        var onset = -1
        for frame in 0..<ready {
            var scale = full
            let remaining = frames - next - frame
            if remaining < fade {
                // A smooth curve, so cutting a loud ring short doesn't click.
                let left = Float(remaining) / Float(fade)
                scale *= left * left * (3 - 2 * left)
            }
            var left = Float(pcm[2 * (next + frame)]) * scale
            let right = Float(pcm[2 * (next + frame) + 1]) * scale
            if mono {
                left = (left + right) / 2
                out[frame] = left
            } else {
                out[2 * frame] = left
                out[2 * frame + 1] = right
            }
            let level = mono ? abs(left) : max(abs(left), abs(right))
            if level > peak { peak = level }
            if onset < 0 && level >= audible { onset = next + frame }
        }
        let width = mono ? 1 : 2
        for index in ready * width..<count * width { out[index] = 0 }
        next += ready
        if posted == 0 {
            if onset >= 0 {
                let base = cycleTime == 0 ? mach_absolute_time() : cycleTime
                post(Report(time: base + UInt64(Double(onset - cycleStart) * ticksPerFrame), peak: peak))
            }
        } else if posted < Self.capacity - 1 && !ended {
            post(Report(peak: peak))
        }
        // The last report always has a place left for it.
        if ready < count && !ended {
            ended = true
            post(Report(last: true))
        }
    }

    private mutating func post(_ report: Report) {
        reports[posted] = report
        posted += 1
        semaphore_signal(wake)
    }
}
