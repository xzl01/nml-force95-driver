import AppKit
if let app = NSWorkspace.shared.frontmostApplication {
    print((app.bundleIdentifier ?? "") + "\t" + (app.localizedName ?? ""))
} else { print("\t") }
