// Draws Dev Notch's app icon: a dark squircle, a black notch at the top with a green status dot, and a ›_ prompt.
// Usage: swift icon.swift out.png (1024 px). build.sh turns it into AppIcon.icns. Keep in step with icon() in poll-control.html.
import AppKit

let S: CGFloat = 1024
let img = NSImage(size: NSSize(width: S, height: S))
img.lockFocus()
let g = NSGraphicsContext.current!.cgContext
g.translateBy(x: 0, y: S); g.scaleBy(x: 1, y: -1) // top-left origin, like the canvas version
let u = S / 32
func rr(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ r: CGFloat) -> CGPath {
    CGPath(roundedRect: CGRect(x: x * u, y: y * u, width: w * u, height: h * u), cornerWidth: r * u, cornerHeight: r * u, transform: nil)
}
// background
g.addPath(rr(1, 1, 30, 30, 7)); g.clip()
let grad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: [NSColor(white: 0.2, alpha: 1).cgColor, NSColor(white: 0.04, alpha: 1).cgColor] as CFArray, locations: [0, 1])!
g.drawLinearGradient(grad, start: .zero, end: CGPoint(x: 0, y: S), options: [])
// notch: square top corners, round bottom ones
g.setFillColor(NSColor.black.cgColor)
g.fill(CGRect(x: 8 * u, y: 0, width: 16 * u, height: 3 * u))
g.addPath(rr(8, 0, 16, 6.5, 3)); g.fillPath()
g.setFillColor(NSColor(red: 0.19, green: 0.82, blue: 0.35, alpha: 1).cgColor)
g.fillEllipse(in: CGRect(x: 20 * u - 1.1 * u, y: 3.2 * u - 1.1 * u, width: 2.2 * u, height: 2.2 * u))
// prompt ›_
g.setStrokeColor(NSColor(white: 0.96, alpha: 1).cgColor)
g.setLineWidth(2.6 * u); g.setLineCap(.round); g.setLineJoin(.round)
g.move(to: CGPoint(x: 9 * u, y: 13 * u)); g.addLine(to: CGPoint(x: 14.5 * u, y: 18 * u)); g.addLine(to: CGPoint(x: 9 * u, y: 23 * u)); g.strokePath()
g.setStrokeColor(NSColor(red: 0.19, green: 0.82, blue: 0.35, alpha: 1).cgColor)
g.move(to: CGPoint(x: 17.5 * u, y: 23 * u)); g.addLine(to: CGPoint(x: 23.5 * u, y: 23 * u)); g.strokePath()
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
