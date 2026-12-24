// Render the website's sharing card during the Mac build. The preview needs no
// network fonts or browser, and no personal data is passed in. — GPT-6.3 Astra
import AppKit

let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1200, pixelsHigh: 630,
                              bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                              colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 32)!
let context = NSGraphicsContext(bitmapImageRep: bitmap)!
NSGraphicsContext.current = context
let cg = context.cgContext
func ink(_ hex: Int, _ alpha: CGFloat = 1) -> NSColor {
    .init(srgbRed: CGFloat(hex >> 16) / 255, green: CGFloat((hex >> 8) & 255) / 255,
          blue: CGFloat(hex & 255) / 255, alpha: alpha)
}
func line(_ a: CGPoint, _ b: CGPoint, _ hex: Int, _ width: CGFloat) {
    cg.setStrokeColor(ink(hex).cgColor)
    cg.setLineWidth(width)
    cg.move(to: a)
    cg.addLine(to: b)
    cg.strokePath()
}
func label(_ words: String, _ x: Double, _ y: Double, _ font: String, _ size: Double,
           _ hex: Int, tracking: Double = 0) {
    (words as NSString).draw(at: .init(x: x, y: y), withAttributes: [
        .font: NSFont(name: font, size: size) ?? NSFont.systemFont(ofSize: size),
        .kern: tracking, .foregroundColor: ink(hex)])
}
let bg = NSGradient(colors: [ink(0x6b2630), ink(0x301219), ink(0x1b0c13)])!
bg.draw(fromCenter: CGPoint(x: 920, y: 340), radius: 20, toCenter: CGPoint(x: 920, y: 340), radius: 910,
        options: [.drawsAfterEndingLocation, .drawsBeforeStartingLocation])
for z in 0..<33 {
    let n = Double(z)
    let ridge = NSBezierPath()
    for step in 0...600 {
        let x = Double(step * 2)
        let h = 38 * sin(x / 128 - n * 0.046) + 13 * cos(x / 63 + n * 0.035)
        let y = 22 + 3.6 * n + h + 22 * sin(x / 241 + n * 0.06) + (x / 1200) * 41
        let p = NSPoint(x: x, y: y)
        if step == 0 { ridge.move(to: p) } else { ridge.line(to: p) }
    }
    ink(0xd7aa71, 0.16 + n / 310).setStroke()
    ridge.stroke()
}
cg.setLineCap(.round)
let centre = NSPoint(x: 906, y: 316)
func disc(_ r: Double) -> NSRect {
    NSRect(x: centre.x - r, y: centre.y - r, width: r * 2, height: r * 2)
}
for radius in [228.0, 245, 270, 304] {
    ink(0xe7b272, 0.13).setStroke()
    NSBezierPath(ovalIn: disc(radius)).stroke()
}
for x in [790.0,1022.0] {
    let end = NSPoint(x: 906 + (x - 906) * 0.61, y: 474)
    line(.init(x: x, y: 654), end, 0x41110e, 16)
    line(.init(x: x, y: 654), end, 0xb5482f, 10)
    line(.init(x: x-3, y: 654), end, 0xee9555, 2)
}
func metal(_ r: Double, _ palette: [Int], _ angle: Double) {
    let edge = NSBezierPath(ovalIn: disc(r))
    NSGradient(colors: palette.map { ink($0) })!.draw(in: edge, angle: angle)
    ink(0xffdfa1, 0.72).setStroke()
    edge.stroke()
}
metal(207, [0x5a290f,0xd99341,0xffdf93,0xa85822,0xffde88,0x793a19], 51)
metal(192, [0xd08c40,0x592408,0x83441a,0xe9a754,0x693316], 61)
metal(165, [0xa3532a,0x7d3f1c,0xe59d49,0xffde8b,0xb4662a], 45)
for r in stride(from: 67.0, through: 201.0, by: 3.5) {
    ink(0x4c1a0a, 0.3).setStroke()
    NSBezierPath(ovalIn: disc(r)).stroke()
}
metal(78, [0x723412,0x54240d,0xc18237], 32)
let boss = NSBezierPath(ovalIn: disc(64))
NSGradient(colors: [ink(0xffefbb),ink(0xe7a952),ink(0x74320e),ink(0xc0732b)])!
    .draw(in: boss, relativeCenterPosition: .init(x: -0.39, y: 0.48))
label("THE", 76, 410, "AvenirNext-DemiBold", 29, 0xf5bd78, tracking: 8)
label("Gong Room", 68, 299, "Georgia", 103, 0xffebc9, tracking: -3.4)
label("Recording and send sounds", 76, 236, "AvenirNext-Medium", 34, 0xf3d6bd)
label("for Agent Flow and Codex", 76, 191, "AvenirNext-Medium", 34, 0xf3d6bd)
context.flushGraphics()
try bitmap.representation(using: .png, properties: [:])!
    .write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
