// Draws Dev Notch's app icon (Enes's pick A, Dec 2026, design/logo-options.html): the code cat, a black cat's head with a ›_ prompt for eyes.
// The tile is 80% of the canvas, Apple's margin, so it is as big as its neighbours in the Dock.
// Usage: swift icon.swift out.png (1024 px). build.sh turns it into AppIcon.icns. Keep in step with icon() in poll-control.html and AppIcon.icon (macOS 26+).
import AppKit

let svg = """
<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 100 100">
<rect x="10" y="10" width="80" height="80" rx="18.5" fill="#ffc53d"/>
<path d="M25 30.5C25 25.5 29 24.5 32 27L42 35Q50 33.2 58 35L68 27C71 24.5 75 25.5 75 30.5V54C75 68.5 64.5 76 50 76S25 68.5 25 54Z" fill="#111113"/>
<path d="M35.5 46.5l7.5 7-7.5 7M52.5 60.5H64.5" fill="none" stroke="#ffffff" stroke-width="5.6" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
NSImage(data: Data(svg.utf8))!.draw(in: NSRect(x: 0, y: 0, width: 1024, height: 1024))
NSGraphicsContext.current!.flushGraphics()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
