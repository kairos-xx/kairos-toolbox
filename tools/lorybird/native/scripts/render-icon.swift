import AppKit
import CoreGraphics
import Foundation

let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: destination, withIntermediateDirectories: true)
let colorspace = CGColorSpace(name: CGColorSpace.sRGB)!
func color(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor { CGColor(red: r, green: g, blue: b, alpha: a) }
func bird() -> CGPath {
    let p = CGMutablePath()
    p.move(to: CGPoint(x: 230, y: 310)); p.addQuadCurve(to: CGPoint(x: 455, y: 400), control: CGPoint(x: 350, y: 305))
    p.addCurve(to: CGPoint(x: 380, y: 710), control1: CGPoint(x: 390, y: 485), control2: CGPoint(x: 335, y: 615))
    p.addCurve(to: CGPoint(x: 560, y: 530), control1: CGPoint(x: 415, y: 620), control2: CGPoint(x: 482, y: 560))
    p.addCurve(to: CGPoint(x: 630, y: 688), control1: CGPoint(x: 588, y: 620), control2: CGPoint(x: 570, y: 662))
    p.addCurve(to: CGPoint(x: 746, y: 648), control1: CGPoint(x: 670, y: 710), control2: CGPoint(x: 730, y: 690))
    p.addLine(to: CGPoint(x: 800, y: 626)); p.addLine(to: CGPoint(x: 742, y: 606))
    p.addCurve(to: CGPoint(x: 604, y: 338), control1: CGPoint(x: 715, y: 480), control2: CGPoint(x: 684, y: 389))
    p.addCurve(to: CGPoint(x: 230, y: 310), control1: CGPoint(x: 481, y: 245), control2: CGPoint(x: 345, y: 261)); p.closeSubpath()
    return p
}
func render(size: Int, menu: Bool) -> NSBitmapImageRep {
    let c = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: size * 4, space: colorspace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    c.scaleBy(x: CGFloat(size) / 1024, y: CGFloat(size) / 1024)
    if menu {
        c.translateBy(x: -148, y: -127); c.scaleBy(x: 1.28, y: 1.28)
        c.setFillColor(color(0,0,0)); c.addPath(bird()); c.fillPath()
    } else {
        let tile = CGPath(roundedRect: CGRect(x: 98, y: 98, width: 828, height: 828), cornerWidth: 188, cornerHeight: 188, transform: nil)
        c.saveGState(); c.setShadow(offset: CGSize(width: 0, height: -19), blur: 45, color: color(0.02,0.08,0.12,0.42)); c.setFillColor(color(0.08,0.22,0.28)); c.addPath(tile); c.fillPath(); c.restoreGState()
        c.saveGState(); c.addPath(tile); c.clip()
        let bg = CGGradient(colorsSpace: colorspace, colors: [color(0.11,0.23,0.32), color(0.035,0.41,0.44), color(0.10,0.60,0.58)] as CFArray, locations: [0,0.58,1])!
        c.drawLinearGradient(bg, start: CGPoint(x: 135,y: 135), end: CGPoint(x: 890,y: 920), options: [.drawsBeforeStartLocation,.drawsAfterEndLocation])
        c.setStrokeColor(color(0.76,0.97,0.95,0.18)); c.setLineWidth(4); c.addPath(tile); c.strokePath()
        c.saveGState(); c.setShadow(offset: CGSize(width: 0,height: -11), blur: 16, color: color(0.02,0.11,0.15,0.26)); c.setFillColor(color(0.93,0.99,0.98)); c.addPath(bird()); c.fillPath(); c.restoreGState()
        let wing = CGMutablePath(); wing.move(to: CGPoint(x: 380,y:710)); wing.addCurve(to: CGPoint(x: 582,y:478), control1: CGPoint(x: 445,y:614), control2: CGPoint(x: 502,y:527)); wing.addQuadCurve(to: CGPoint(x: 455,y:400), control: CGPoint(x: 527,y:428)); wing.addCurve(to: CGPoint(x: 380,y:710), control1: CGPoint(x: 390,y:485), control2: CGPoint(x: 335,y:615)); wing.closeSubpath()
        c.saveGState(); c.addPath(wing); c.clip(); let wingGradient = CGGradient(colorsSpace: colorspace, colors: [color(0.48,0.82,0.83),color(0.94,1,1)] as CFArray, locations: [0,1])!; c.drawLinearGradient(wingGradient,start: CGPoint(x:430,y:430),end: CGPoint(x:400,y:710),options: [.drawsBeforeStartLocation,.drawsAfterEndLocation]); c.restoreGState()
        let beak = CGMutablePath(); beak.move(to: CGPoint(x:746,y:648)); beak.addLine(to: CGPoint(x:800,y:626)); beak.addLine(to: CGPoint(x:742,y:606)); beak.closeSubpath(); c.setFillColor(color(1,0.78,0.36)); c.addPath(beak); c.fillPath()
        c.setFillColor(color(0.07,0.31,0.34)); c.fillEllipse(in: CGRect(x: 693,y: 648,width: 17,height: 17))
        c.restoreGState()
    }
    return NSBitmapImageRep(cgImage: c.makeImage()!)
}
for (name, pixels) in [("icon_16x16",16),("icon_16x16@2x",32),("icon_32x32",32),("icon_32x32@2x",64),("icon_128x128",128),("icon_128x128@2x",256),("icon_256x256",256),("icon_256x256@2x",512),("icon_512x512",512),("icon_512x512@2x",1024)] {
    try render(size: pixels, menu: false).representation(using: .png, properties: [:])!.write(to: destination.appendingPathComponent(name + ".png"))
}
try render(size: 36, menu: true).representation(using: .png, properties: [:])!.write(to: destination.deletingLastPathComponent().appendingPathComponent("LorybirdMenu.png"))
