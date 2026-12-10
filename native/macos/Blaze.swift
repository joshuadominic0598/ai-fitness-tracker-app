import AppKit
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    var localURL: URL!
    var config: [String: Any] = [:]
    var ownsServer = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        buildMenu()
        let resources = Bundle.main.resourceURL!
        do {
            config = try JSONSerialization.jsonObject(with: Data(contentsOf: resources.appendingPathComponent("desktop.json"))) as? [String: Any] ?? [:]
            let configuration = WKWebViewConfiguration()
            configuration.userContentController.add(self, name: "blaze")
            configuration.websiteDataStore = .default()
            web = WKWebView(frame: .zero, configuration: configuration)
            web.navigationDelegate = self
            web.uiDelegate = self
            window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1380, height: 900), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            window.minSize = NSSize(width: 780, height: 600)
            window.title = "Blaze Athletics"
            window.isReleasedWhenClosed = false
            window.contentView = web
            window.center()
            window.setFrameAutosaveName("BlazeMainWindow")
            if !CommandLine.arguments.contains("--background") {
                window.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
            }
            web.loadHTMLString("<html style='background:#100c1c;color:#e9ddff;font:20px -apple-system'><body style='padding:60px'><h1>Blaze Athletics</h1><p>Opening your journal…</p></body></html>", baseURL: nil)
            DispatchQueue.global().async { self.startServer(resources: resources) }
        } catch { showError(error.localizedDescription) }
    }

    func startServer(resources: URL) {
        let preferred = config["port"] as? Int ?? 8876
        let identity = config["workspace_id"] as? String ?? ""
        // Reuse only our native server for exactly this journal. Never steal an occupied port.
        for port in preferred..<(preferred + 10) {
            let url = URL(string: "http://127.0.0.1:\(port)")!
            if let data = health(url), let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                if value["app"] as? String == "blaze-desktop" && value["workspace_id"] as? String == identity {
                    ready(url); return
                }
                continue
            }
            let process = Process()
            process.executableURL = URL(fileURLWithPath: config["python"] as? String ?? "/usr/bin/python3")
            process.arguments = ["-m", "fitness_tracker.desktop", "--port", String(port), "--data-dir", config["data_dir"] as! String, "--workspace", config["workspace"] as! String]
            var environment = ProcessInfo.processInfo.environment
            environment["PYTHONPATH"] = resources.appendingPathComponent("engine/src").path
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
            process.environment = environment
            let logURL = URL(fileURLWithPath: config["data_dir"] as! String).appendingPathComponent("desktop-server.log")
            FileManager.default.createFile(atPath: logURL.path, contents: nil)
            if let log = try? FileHandle(forWritingTo: logURL) {
                log.seekToEndOfFile(); process.standardOutput = log; process.standardError = log
            }
            do { try process.run() } catch { DispatchQueue.main.async { self.showError(error.localizedDescription) }; return }
            for _ in 0..<80 {
                if let data = health(url), let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any], value["app"] as? String == "blaze-desktop", value["workspace_id"] as? String == identity {
                    server = process; ownsServer = true; ready(url); return
                }
                if !process.isRunning { break }
                Thread.sleep(forTimeInterval: 0.15)
            }
            if process.isRunning { process.terminate() }
        }
        DispatchQueue.main.async { self.showError("Could not start the local journal. Check desktop-server.log in your journal folder.") }
    }

    func health(_ url: URL) -> Data? {
        let semaphore = DispatchSemaphore(value: 0)
        var result: Data?
        var request = URLRequest(url: url.appendingPathComponent("api/health")); request.timeoutInterval = 0.4
        URLSession.shared.dataTask(with: request) { data, _, _ in result = data; semaphore.signal() }.resume()
        _ = semaphore.wait(timeout: .now() + 0.7)
        return result
    }

    func ready(_ url: URL) {
        DispatchQueue.main.async { self.localURL = url; self.web.load(URLRequest(url: url)) }
    }
    func showError(_ message: String) {
        let alert = NSAlert(); alert.messageText = "Blaze Athletics could not open"; alert.informativeText = message; alert.runModal()
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window?.makeKeyAndOrderFront(nil); return true
    }
    func applicationDidBecomeActive(_ notification: Notification) {
        web?.evaluateJavaScript("window.dispatchEvent(new Event('blaze-refresh'))", completionHandler: nil)
    }
    func applicationWillTerminate(_ notification: Notification) {
        if ownsServer, let process = server, process.isRunning { process.terminate() }
    }
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let origin = message.frameInfo.request.url,
              origin.host == "127.0.0.1", origin.port == localURL?.port,
              let body = message.body as? [String: Any] else { return }
        if body["action"] as? String == "copy", let text = body["text"] as? String {
            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(text, forType: .string)
        }
        if body["action"] as? String == "export" { exportJournal() }
        if body["action"] as? String == "openAgent", let text = body["prompt"] as? String,
           let target = body["url"] as? String, let url = URL(string: target),
           ["https", "codex", "claude"].contains(url.scheme ?? "") {
            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(text, forType: .string)
            NSWorkspace.shared.open(url)
        }
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "about" || (url.host == "127.0.0.1" && url.port == localURL?.port) { decisionHandler(.allow); return }
        if ["https", "codex", "claude"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, ["https", "codex", "claude"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        return nil
    }
    @objc func reloadJournal() { web?.reload() }
    @objc func openAgent() { web?.evaluateJavaScript("location.hash='coach'", completionHandler: nil) }
    @objc func exportJournal() {
        guard let url = localURL?.appendingPathComponent("api/export") else { return }
        let panel = NSSavePanel(); panel.nameFieldStringValue = "Blaze journal backup.json"
        if panel.runModal() == .OK, let destination = panel.url {
            URLSession.shared.dataTask(with: url) { data, _, _ in if let data = data { try? data.write(to: destination) } }.resume()
        }
    }
    func buildMenu() {
        let menu = NSMenu()
        let appItem = NSMenuItem(); let appMenu = NSMenu(); appItem.submenu = appMenu
        appMenu.addItem(withTitle: "Quit Blaze Athletics", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(appItem)
        let editItem = NSMenuItem(); let edit = NSMenu(title: "Edit"); editItem.submenu = edit
        for (title, action, key) in [("Undo", Selector(("undo:")), "z"), ("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")] { edit.addItem(withTitle: title, action: action, keyEquivalent: key) }
        menu.addItem(editItem)
        let journalItem = NSMenuItem(); let journal = NSMenu(title: "Journal"); journalItem.submenu = journal
        journal.addItem(withTitle: "Refresh journal", action: #selector(reloadJournal), keyEquivalent: "r").target = self
        journal.addItem(withTitle: "Your agent", action: #selector(openAgent), keyEquivalent: "l").target = self
        journal.addItem(withTitle: "Export journal backup…", action: #selector(exportJournal), keyEquivalent: "e").target = self
        menu.addItem(journalItem); NSApp.mainMenu = menu
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
