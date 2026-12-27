// Vector drawing of the RobotOps arm, rendered at each Finder icon resolution.
import AppKit

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
func rgb(_ value: Int) -> NSColor {
  NSColor(
    srgbRed: CGFloat(value >> 16) / 255, green: CGFloat(value >> 8 & 255) / 255,
    blue: CGFloat(value & 255) / 255, alpha: 1)
}
func circle(_ point: NSPoint, _ radius: CGFloat, _ color: NSColor) {
  color.setFill()
  NSBezierPath(
    ovalIn: CGRect(x: point.x - radius, y: point.y - radius, width: radius * 2, height: radius * 2)
  ).fill()
}
func stroke(_ points: [CGPoint], _ width: CGFloat, _ color: NSColor) {
  let path = NSBezierPath()
  path.move(to: points[0])
  for p in points.dropFirst() { path.line(to: p) }
  path.lineCapStyle = .round
  path.lineJoinStyle = .round
  path.lineWidth = width
  color.setStroke()
  path.stroke()
}
for size in [16, 32, 128, 256, 512] {
  for scale in [1, 2] {
    let pixels = size * scale
    let bitmap = NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
      bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
      colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let ctx = NSGraphicsContext.current!.cgContext
    ctx.scaleBy(x: CGFloat(pixels) / 1024, y: CGFloat(pixels) / 1024)
    let tile = NSBezierPath(
      roundedRect: CGRect(x: 100, y: 100, width: 824, height: 824), xRadius: 184, yRadius: 184)
    ctx.saveGState()
    ctx.setShadow(
      offset: CGSize(width: 0, height: -18), blur: 28,
      color: NSColor.black.withAlphaComponent(0.33).cgColor)
    rgb(0x0a1d27).setFill()
    tile.fill()
    ctx.restoreGState()
    NSGradient(starting: rgb(0x08161e), ending: rgb(0x204856))!.draw(in: tile, angle: 82)
    tile.lineWidth = 5
    NSColor.white.withAlphaComponent(0.19).setStroke()
    tile.stroke()
    let mint = rgb(0x66f0cb)
    let ink = rgb(0x112d39)
    let white = rgb(0xe7fffa)
    let base = CGPoint(x: 330, y: 390)
    let elbow = CGPoint(x: 451, y: 681)
    let wrist = CGPoint(x: 718, y: 562)
    if pixels >= 64 {
      let guide = NSBezierPath()
      guide.appendArc(withCenter: base, radius: 320, startAngle: 35, endAngle: 106)
      guide.lineWidth = 9
      rgb(0x41747b).setStroke()
      guide.stroke()
    }
    stroke([CGPoint(x: 246, y: 277), CGPoint(x: 418, y: 277)], 64, white)
    stroke([CGPoint(x: 330, y: 277), base, elbow], 86, mint)
    stroke([elbow, wrist], 84, white)
    for (point, radius) in [(base, 79.0), (elbow, 97.0), (wrist, 62.0)] {
      circle(point, radius, ink)
      circle(point, radius - 10, mint)
      circle(point, radius * 0.34, ink)
    }
    stroke(
      [
        CGPoint(x: 666, y: 383), CGPoint(x: 641, y: 439), CGPoint(x: 685, y: 463),
        CGPoint(x: 752, y: 463), CGPoint(x: 793, y: 439), CGPoint(x: 768, y: 383),
      ], 34, white)
    stroke([CGPoint(x: 718, y: 502), CGPoint(x: 718, y: 468)], 38, white)
    circle(CGPoint(x: 718, y: 303), 49, rgb(0xffb065))
    NSGraphicsContext.restoreGraphicsState()
    let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
    try bitmap.representation(using: .png, properties: [:])!.write(
      to: folder.appendingPathComponent(name))
  }
}
