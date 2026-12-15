import Foundation
import IOKit
import IOKit.hid

let mgr = IOHIDManagerCreate(kCFAllocatorDefault, IOOptionBits(kIOHIDOptionsTypeNone))
let matching: [String: Any] = [kIOHIDVendorIDKey: 0x0483, kIOHIDProductIDKey: 0x5740]
IOHIDManagerSetDeviceMatching(mgr, matching as CFDictionary)
IOHIDManagerScheduleWithRunLoop(mgr, CFRunLoopGetCurrent(), CFRunLoopMode.defaultMode.rawValue)
IOHIDManagerOpen(mgr, IOOptionBits(kIOHIDOptionsTypeNone))
RunLoop.current.run(until: Date().addingTimeInterval(1.0))
if let devs = IOHIDManagerCopyDevices(mgr) as? Set<IOHIDDevice> {
  print("devices:", devs.count)
  for (i, d) in devs.enumerated() {
    let up = (IOHIDDeviceGetProperty(d, kIOHIDPrimaryUsagePageKey as CFString) as? NSNumber)?.intValue ?? -1
    let us = (IOHIDDeviceGetProperty(d, kIOHIDPrimaryUsageKey as CFString) as? NSNumber)?.intValue ?? -1
    let mxF = (IOHIDDeviceGetProperty(d, kIOHIDMaxFeatureReportSizeKey as CFString) as? NSNumber)?.intValue ?? -1
    let mxI = (IOHIDDeviceGetProperty(d, kIOHIDMaxInputReportSizeKey as CFString) as? NSNumber)?.intValue ?? -1
    let mxO = (IOHIDDeviceGetProperty(d, kIOHIDMaxOutputReportSizeKey as CFString) as? NSNumber)?.intValue ?? -1
    print("[\(i)] usagePage=\(up) usage=\(us) maxFeature=\(mxF) maxInput=\(mxI) maxOutput=\(mxO)")
    if let desc = IOHIDDeviceGetProperty(d, kIOHIDReportDescriptorKey as CFString) as? Data {
      print("descriptor \(desc.count) bytes")
      try? desc.write(to: URL(fileURLWithPath: "\(FileManager.default.currentDirectoryPath)/hid_report_descriptor.bin"))
    } else { print("no descriptor property") }
  }
} else { print("no devices") }
