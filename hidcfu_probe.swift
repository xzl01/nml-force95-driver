import Foundation
import IOKit
import IOKit.hid

let mgr = IOHIDManagerCreate(kCFAllocatorDefault, IOOptionBits(kIOHIDOptionsTypeSeizeDevice))
let matching: [String: Any] = [kIOHIDVendorIDKey: 0x0483, kIOHIDProductIDKey: 0x5740]
IOHIDManagerSetDeviceMatching(mgr, matching as CFDictionary)
IOHIDManagerScheduleWithRunLoop(mgr, CFRunLoopGetCurrent(), CFRunLoopMode.defaultMode.rawValue)
IOHIDManagerOpen(mgr, IOOptionBits(kIOHIDOptionsTypeSeizeDevice))
RunLoop.current.run(until: Date().addingTimeInterval(1.0))
guard let devs = IOHIDManagerCopyDevices(mgr) as? Set<IOHIDDevice>, let d = devs.first else { print("no device"); exit(1) }
let rc = IOHIDDeviceOpen(d, IOOptionBits(kIOHIDOptionsTypeSeizeDevice))
print("open rc", rc)
var buf = [UInt8](repeating: 0, count: 61)
var len: CFIndex = 61
let r = IOHIDDeviceGetReport(d, kIOHIDReportTypeFeature, 0x20, &buf, &len)
print("getReport rc", r, "len", len)
print("hex:", buf.prefix(Int(len)).map { String(format: "%02x", $0) }.joined(separator: " "))
let ascii = buf.prefix(Int(len)).map { (($0 >= 32 && $0 < 127) ? Character(UnicodeScalar($0)) : ".") }
print("ascii:", String(ascii))
