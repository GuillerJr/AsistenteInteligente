import CryptoKit
import Foundation
import XCTest
@testable import DesktopCore

@MainActor
final class BrowserAutomationCDPTests: XCTestCase {
    private func op(_ args: [String: RPCValue]) -> [String: RPCValue] {
        var result = args
        result["operation_id"] = .string(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased())
        return result
    }

    func testAttachmentUsesOneExactTargetAndResetDoesNotCloseOwnerTab() async throws {
        let fixture = try BrowserCDPFixture(mode: "normal")
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let result = try await executor.execute("browser_attach", arguments: op([
                "endpoint": .string(fixture.origin), "target_id": .string("fixture-target")]))
            XCTAssertEqual(result["mode"].string, "attached")
            XCTAssertEqual(result["network_scope"].string, "existing_browser_owner_network")
            XCTAssertEqual(result["text"].string, "CDP PRUEBA SINTETICA")
            let tab = try XCTUnwrap(result["tab_id"].string)
            let actionArgs = op(["tab_id": .string(tab), "expected_origin": .string(fixture.origin),
                "snapshot_id": result["snapshot_id"], "ref": .string("r1"), "action": .string("click")])
            let acted = try await executor.execute("browser_action", arguments: actionArgs)
            XCTAssertEqual(acted["action_dispatched"].bool, true)
            do { _ = try await executor.execute("browser_action", arguments: actionArgs); XCTFail("no resend") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
            let close = try await executor.execute("browser_close", arguments: op(["tab_id": .string(tab), "expected_origin": .string(fixture.origin)]))
            XCTAssertEqual(close["closed"].bool, false)
            XCTAssertEqual(close["detached"].bool, true)
            await executor.reset()
            let records = fixture.records()
            let methods = records.compactMap { $0["method"].string }
            XCTAssertEqual(methods.filter { $0 == "Target.closeTarget" }.count, 0)
            XCTAssertEqual(methods.filter { $0 == "Target.getTargets" }.count, 0)
            XCTAssertEqual(records.filter { $0["path"].string == "/devtools/page/fixture-target" }.count, 1)
            XCTAssertEqual(records.filter { $0["effect"].bool == true }.count, 1)
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testWrongTargetRejectedBeforeDOMOrAction() async throws {
        let fixture = try BrowserCDPFixture(mode: "wrong")
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            do {
                _ = try await executor.execute("browser_attach", arguments: op([
                    "endpoint": .string(fixture.origin), "target_id": .string("fixture-target")]))
                XCTFail("wrong target")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
            let methods = fixture.records().compactMap { $0["method"].string }
            XCTAssertEqual(methods, ["Target.getTargetInfo"])
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testLostActionReplyIsUncertainAndNeverResent() async throws {
        let fixture = try BrowserCDPFixture(mode: "drop")
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await executor.execute("browser_attach", arguments: op([
                "endpoint": .string(fixture.origin), "target_id": .string("fixture-target")]))
            let args = op(["tab_id": opened["tab_id"], "expected_origin": .string(fixture.origin),
                "snapshot_id": opened["snapshot_id"], "ref": .string("r1"), "action": .string("click")])
            do { _ = try await executor.execute("browser_action", arguments: args); XCTFail("lost reply") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .uncertainEffect) }
            do { _ = try await executor.execute("browser_action", arguments: args); XCTFail("no replay") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
            XCTAssertEqual(fixture.records().filter { $0["effect"].bool == true }.count, 1)
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testExtendedAttachedActionsStayOnExplicitPageAndDoNotSendFilePaths() async throws {
        let fixture = try BrowserCDPFixture(mode: "extended")
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        let data = Data("ARCHIVO CDP SINTÉTICO 9243".utf8)
        let hash = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        do {
            let attached = try await executor.execute("browser_attach", arguments: op([
                "endpoint": .string(fixture.origin), "target_id": .string("fixture-target"),
            ]))
            let uploaded = try await executor.execute("browser_upload", arguments: op([
                "tab_id": attached["tab_id"], "snapshot_id": attached["snapshot_id"], "ref": .string("r1"),
                "expected_origin": .string(fixture.origin), "expected_form_url": .string(fixture.origin + "/post"),
                "filename": .string("fixture.txt"), "sha256": .string(hash), "bytes_base64": .string(data.base64EncodedString()),
            ]))
            XCTAssertEqual(uploaded["file_selected"].bool, true)
            let observed = try await executor.execute("browser_observe", arguments: op([
                "tab_id": attached["tab_id"], "expected_origin": .string(fixture.origin),
            ]))
            let batch = try await executor.execute("browser_action_batch", arguments: op([
                "tab_id": attached["tab_id"], "snapshot_id": observed["snapshot_id"], "expected_origin": .string(fixture.origin),
                "actions": .array([.object(["ref": .string("r2"), "action": .string("fill"), "text": .string("CDP SEGUNDO EFECTO")])]),
            ]))
            XCTAssertEqual(batch["completed_steps"].integer, 1)
            XCTAssertEqual(batch["succeeded"].bool, true)
            await executor.reset()
            let records = fixture.records()
            XCTAssertEqual(records.compactMap { $0["path"].string }, ["/devtools/page/fixture-target"])
            let methods = records.compactMap { $0["method"].string }
            XCTAssertFalse(methods.contains("DOM.setFileInputFiles"))
            XCTAssertFalse(methods.contains("Target.getTargets"))
            let upload = try XCTUnwrap(records.first { $0["file_bytes"].string != nil })
            XCTAssertEqual(upload["file_bytes"].string, data.base64EncodedString())
            XCTAssertEqual(upload["file_name"].string, "fixture.txt")
            XCTAssertEqual(records.filter { $0["effect"].bool == true }.count, 2)
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testCDPRejectsExternalDiscoveryAndHasFiniteReplyTimeout() async throws {
        for endpoint in ["http://example.com:9222", "ws://127.0.0.1:9222/devtools/browser/a", "http://user:pass@127.0.0.1:9222", "http://localhost:9222"] {
            XCTAssertThrowsError(try BrowserAutomationCDP(endpoint: URL(string: endpoint)!, targetID: "fixture-target"))
        }
        let fixture = try BrowserCDPFixture(mode: "hold")
        let connection = try BrowserAutomationCDP(endpoint: URL(string: fixture.origin)!, targetID: "fixture-target")
        let started = ProcessInfo.processInfo.systemUptime
        do { _ = try await connection.call("Target.getTargetInfo", params: ["targetId": .string("fixture-target")]); XCTFail("timeout") }
        catch { XCTAssertLessThan(ProcessInfo.processInfo.systemUptime - started, 9) }
        connection.close()
        XCTAssertEqual(fixture.records().filter { $0["method"].string == "Target.getTargetInfo" }.count, 1)
        let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
    }

    private func withDialog(_ mode: String, kind: String = "prompt", accept: Bool = true,
                            prompt: String? = "DECISIÓN 5284",
                            check: (BrowserAutomationExecutor, BrowserCDPFixture, [String: RPCValue]) async throws -> Void)
        async throws {
        let fixture = try BrowserCDPFixture(mode: mode)
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let tab = try await executor.execute("browser_attach", arguments: op([
                "endpoint": .string(fixture.origin), "target_id": .string("fixture-target"),
            ]))
            var args = op(["tab_id": tab["tab_id"], "expected_origin": .string(fixture.origin),
                "snapshot_id": tab["snapshot_id"], "ref": .string("r1"),
                "dialog_type": .string(kind), "expected_message": .string("¿Continuar en Chrome?"),
                "accept": .bool(accept)])
            if let prompt { args["prompt_text"] = .string(prompt) }
            try await check(executor, fixture, args)
            await executor.reset()
            XCTAssertFalse(fixture.records().contains { $0["method"].string == "Target.closeTarget" })
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testReviewedCDPDialogCorrelatesSignalsAndAcknowledgesExactDecisionOnce() async throws {
        let cases: [(String, String, Bool, String?)] = [
            ("dialog-prompt", "prompt", true, "DECISIÓN 5284"),
            ("dialog-confirm", "confirm", false, nil),
            ("dialog-alert", "alert", true, nil),
        ]
        for (mode, kind, accept, prompt) in cases {
            try await withDialog(mode, kind: kind, accept: accept, prompt: prompt) { executor, fixture, args in
                let result = try await executor.execute("browser_dialog", arguments: args)
                XCTAssertEqual(result["succeeded"].bool, true, mode)
                XCTAssertEqual(result["dialog_resolved"].bool, true, mode)
                XCTAssertEqual(result["accepted"].bool, accept, mode)
                XCTAssertEqual(result["effect_status"].string, "known", mode)
                let rows = fixture.records()
                let calls = rows.filter { $0["method"].string == "Page.handleJavaScriptDialog" }
                let sent = try XCTUnwrap(calls.first?["params"].object, mode)
                XCTAssertEqual(calls.count, 1, mode)
                XCTAssertEqual(sent["accept"], .bool(accept), mode)
                XCTAssertEqual(sent["promptText"], prompt.map { .string($0) }, mode)
                let binding = try XCTUnwrap(rows.first { $0["method"].string == "Runtime.addBinding" }?["params"], mode)
                XCTAssertEqual(binding["executionContextId"].integer, 7, mode)
                XCTAssertEqual(rows.first { $0["method"].string == "Runtime.removeBinding" }?["params"]["name"],
                               binding["name"], mode)
                do { _ = try await executor.execute("browser_dialog", arguments: args); XCTFail("no replay") }
                catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
                XCTAssertEqual(fixture.records().filter { $0["dialog_click"].bool == true }.count, 1, mode)
            }
        }
    }

    func testReviewedCDPDialogRejectsOtherMessagesFramesAndReplacementDuringReview() async throws {
        for mode in ["dialog-message", "dialog-frame", "dialog-url", "dialog-replaced", "dialog-navigated"] {
            try await withDialog(mode) { executor, fixture, args in
                let result = try await executor.execute("browser_dialog", arguments: args)
                XCTAssertEqual(result["error"].string, "browser_dialog_mismatch", mode)
                XCTAssertEqual(result["dialog_resolved"].bool, false, mode)
                XCTAssertEqual(result["effect_status"].string, "unknown", mode)
                XCTAssertFalse(fixture.records().contains { $0["method"].string == "Page.handleJavaScriptDialog" }, mode)
                let status = try await executor.execute("browser_status", arguments: [:])
                XCTAssertEqual(status["tabs"].array?.count, 0, mode)
            }
        }
    }

    func testReviewedCDPDialogDoesNotReplyAfterAuthorityRevocationOrCancellation() async throws {
        for (revokedAt, cancel) in [(3, false), (4, false), (4, true)] {
            try await withDialog("dialog-prompt") { executor, fixture, args in
                let id = try XCTUnwrap(args["operation_id"]?.string)
                var checks = 0
                executor.beforeEffect = { operation in
                    guard operation == id else { return }
                    checks += 1
                    if checks == revokedAt {
                        if cancel { await executor.cancel(operationID: id) }
                        else { throw RPCFailure.disconnected }
                    }
                }
                do {
                    let result = try await executor.execute("browser_dialog", arguments: args)
                    XCTAssertFalse(cancel)
                    XCTAssertEqual(result["error"].string, "browser_dialog_authority_unavailable")
                    XCTAssertEqual(result["effect_status"].string, "unknown")
                } catch {
                    XCTAssertTrue(cancel)
                    XCTAssertEqual(error as? BrowserAutomationError, .uncertainEffect)
                }
                XCTAssertEqual(checks, revokedAt)
                XCTAssertEqual(fixture.records().filter { $0["dialog_click"].bool == true }.count, 1)
                XCTAssertFalse(fixture.records().contains { $0["method"].string == "Page.handleJavaScriptDialog" })
            }
        }
    }

    func testReviewedCDPDialogLostReplyIsUncertainAndNeverReplayed() async throws {
        try await withDialog("dialog-drop") { executor, fixture, args in
            do { _ = try await executor.execute("browser_dialog", arguments: args); XCTFail("lost ACK") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .uncertainEffect) }
            do { _ = try await executor.execute("browser_dialog", arguments: args); XCTFail("no replay") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
            XCTAssertEqual(fixture.records().filter { $0["method"].string == "Page.handleJavaScriptDialog" }.count, 1)
        }
    }

    func testReviewedCDPClickWithoutDialogKeepsAConfirmedClickAndNoDecision() async throws {
        try await withDialog("dialog-absent") { executor, fixture, args in
            let result = try await executor.execute("browser_dialog", arguments: args)
            XCTAssertEqual(result["error"].string, "browser_dialog_not_seen")
            XCTAssertEqual(result["action_dispatched"].bool, true)
            XCTAssertEqual(result["dialog_resolved"].bool, false)
            XCTAssertEqual(result["effect_status"].string, "known")
            XCTAssertFalse(fixture.records().contains { $0["method"].string == "Page.handleJavaScriptDialog" })
        }
    }
}

@MainActor
private final class BrowserCDPFixture {
    let origin: String
    let directory: URL
    private let fixture: FixtureProcess

    init(mode: String) throws {
        directory = URL(fileURLWithPath: "/private/tmp/jarvis-browser-cdp-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
            attributes: [.posixPermissions: 0o700])
        let process = Process(), output = Pipe()
        process.executableURL = URL(fileURLWithPath: ProcessInfo.processInfo.environment["JARVIS_DESKTOP_PYTHON"] ?? "/usr/bin/python3")
        process.arguments = ["-I", "-u", "-c", LoopbackHTTPFixture.script(Self.script), directory.path, mode]
        process.environment = ["PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"]
        process.standardOutput = output; process.standardError = FileHandle.nullDevice
        fixture = FixtureProcess(process); try fixture.run()
        var line = Data()
        while !line.contains(10), line.count < 128 {
            let next = output.fileHandleForReading.readData(ofLength: 1)
            if next.isEmpty { throw BrowserAutomationError.unavailable }; line.append(next)
        }
        guard let port = Int(String(decoding: line, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)) else { throw BrowserAutomationError.unavailable }
        origin = "http://127.0.0.1:\(port)"
    }
    func records() -> [RPCValue] {
        (try? String(contentsOf: directory.appendingPathComponent("wire.jsonl"), encoding: .utf8))?
            .split(separator: "\n").compactMap { try? JSONDecoder().decode(RPCValue.self, from: Data($0.utf8)) } ?? []
    }
    func stop() async -> FixtureProcess.StopResult {
        let result = await fixture.stop()
        if result == .stopped { try? FileManager.default.removeItem(at: directory) }
        return result
    }

    static let script = #"""
import base64,hashlib,http.server,json,pathlib,struct,sys,time
root=pathlib.Path(sys.argv[1]);mode=sys.argv[2]
def log(value):
 with (root/'wire.jsonl').open('a') as f:f.write(json.dumps(value)+'\n')
class Handler(http.server.BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def do_GET(self):
  log({'path':self.path})
  if self.path!='/devtools/page/fixture-target' or self.headers.get('Upgrade','').lower()!='websocket':self.send_error(404);return
  self.send_response(101);self.send_header('Upgrade','websocket');self.send_header('Connection','Upgrade')
  self.send_header('Sec-WebSocket-Accept',base64.b64encode(hashlib.sha1((self.headers['Sec-WebSocket-Key']+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode());self.end_headers()
  origin='http://127.0.0.1:'+str(self.server.server_port);url=origin+'/page'
  dialog_kind={'dialog-alert':'alert','dialog-confirm':'confirm'}.get(mode,'prompt')
  binding=None;pending_click=None
  def send(message):
   payload=json.dumps(message).encode()
   frame=bytes([0x81,len(payload)]) if len(payload)<126 else b'\x81\x7e'+struct.pack('!H',len(payload))
   self.connection.sendall(frame+payload)
  def reply(id,result):send({'id':id,'result':result})
  def event(method,params):send({'method':method,'params':params})
  def signal(phase):event('Runtime.bindingCalled',{'name':binding,'executionContextId':7,'payload':phase})
  def evaluation(answer):return {'result':{'type':'string','value':json.dumps(answer)}}
  try:
   while True:
    head=self.rfile.read(2)
    if len(head)<2:return
    if head[0]&15==8:return
    size=head[1]&127
    if size==126:size=struct.unpack('!H',self.rfile.read(2))[0]
    elif size==127:size=struct.unpack('!Q',self.rfile.read(8))[0]
    if size>131072:return
    mask=self.rfile.read(4) if head[1]&128 else b''
    raw=self.rfile.read(size)
    if mask:raw=bytes(v^mask[i%4] for i,v in enumerate(raw))
    value=json.loads(raw);method=value['method'];params=value.get('params',{});log({'method':method,'params':params})
    if mode=='hold':time.sleep(20);return
    result={}
    if method=='Target.getTargetInfo':
     if pending_click and mode=='dialog-replaced':
      event('Page.javascriptDialogClosed',{'frameId':'root','result':False,'userInput':''})
      event('Page.javascriptDialogOpening',{'frameId':'root','url':url,'type':'prompt','message':'OTRO DIÁLOGO'})
     if pending_click and mode=='dialog-navigated':
      event('Page.navigatedWithinDocument',{'frameId':'root','url':url+'#other'})
     result={'targetInfo':{'targetId':'wrong-target' if mode=='wrong' else 'fixture-target','type':'page','url':url}}
    elif method=='Page.getFrameTree':result={'frameTree':{'frame':{'id':'root','url':url}}}
    elif method=='Page.createIsolatedWorld':result={'executionContextId':7}
    elif method=='Page.navigate':url=params['url'];result={'frameId':'root'}
    elif method=='Runtime.addBinding':binding=params['name']
    elif method=='Page.handleJavaScriptDialog':
     if not pending_click:return
     if mode=='dialog-drop':self.close_connection=True;return
     event('Page.javascriptDialogClosed',{'frameId':'root','result':params['accept'],'userInput':params.get('promptText','')})
     signal('end')
     reply(pending_click,evaluation({'dispatched':True,'verified':False}))
     pending_click=None
    elif method=='Runtime.evaluate':
     args=json.loads(params['expression'].rsplit('})(',1)[1][:-1])
     file_input={'ref':'r1','tag':'input','role':'input','label':'Archivo CDP','value':None,'type':'file','href':None,'disabled':False,'form_action':origin+'/post'}
     text_input={'ref':'r2','tag':'input','role':'input','label':'Entrada CDP','value':'','type':'text','href':None,'disabled':False}
     button={'ref':'r1','tag':'button','role':'button','label':'Accion CDP','value':None,'type':'','href':None,'disabled':False}
     if 'snapshot' in args:answer={'snapshot_id':args['snapshot'],'url':url,'origin':origin,'title':'CDP','text':'CDP PRUEBA SINTETICA','elements':[file_input,text_input] if mode=='extended' else [button],'truncated':False,'frame_scope':'main','external_unverified':True}
     elif 'const row=state.describe(e)' in params['expression']:
      element=(file_input if args['ref']=='r1' else text_input) if mode=='extended' else {'href':None}
      answer={'element':element,'form_action':element.get('form_action')}
     elif 'bytes_base64' in args:
      log({'effect':True,'file_bytes':args['bytes_base64'],'file_name':args['filename']})
      answer={'dispatched':True,'verified':True}
     elif 'dialog_binding' in args:
      if args['dialog_binding']!=binding or params['contextId']!=7:return
      log({'dialog_click':True})
      if mode!='dialog-confirm':signal('begin')
      if mode=='dialog-absent':
       signal('end')
       answer={'dispatched':True,'verified':False}
      else:
       event('Page.javascriptDialogOpening',{'frameId':'child' if mode=='dialog-frame' else 'root',
          'url':url+'#other' if mode=='dialog-url' else url,'type':dialog_kind,
          'message':'MENSAJE DISTINTO' if mode=='dialog-message' else '¿Continuar en Chrome?',
          'hasBrowserHandler':True})
       if mode=='dialog-confirm':signal('begin')
       pending_click=value['id']
       continue
     else:
      log({'effect':True});answer={'dispatched':True,'verified':mode=='extended'}
      if mode=='drop':return
     result=evaluation(answer)
    reply(value['id'],result)
  except (ConnectionError,OSError,json.JSONDecodeError):return
 def log_message(self,*args):pass
server=LoopbackHTTPServer(('127.0.0.1',0),Handler);server.daemon_threads=True
print(server.server_port,flush=True);server.serve_forever()
"""#
}
