import QtQuick
import QtTest
import "../../shell/island/views"
import "../../shell/island/ReactiveModel.js" as Reactive
import "../../shell/island/IslandModel.js" as Island

Rectangle {
    id: panel
    width: Island.sizes.approval.w
    height: Island.sizes.approval.h
    color: "#10141e"
    property var pendingApproval: null

    ApprovalCard { id: card; anchors.fill: parent; bridge: panel }

    TestCase {
        name: "IslandApproval"
        when: windowShown

        function test_request_and_local_dismissal() {
            panel.pendingApproval = Reactive.approvalRequest('{"event":"approval_request","agent":"Editor","tool":"Read","target":"notes.txt"}')
            verify(card.visible)
            compare(findChild(card, "approval-heading").text, "Editor requests permission")
            compare(findChild(card, "approval-details").text, "Read: notes.txt")
            const dismiss = findChild(card, "dismiss-approval")
            verify(waitForRendering(card))
            mouseClick(dismiss)
            verify(!card.visible)
            compare(panel.pendingApproval, null)
        }

        function test_replacement_and_unavailable_hook() {
            panel.pendingApproval = Reactive.approvalRequest('{"event":"approval_request","agent_name":"Editor","target":"notes.txt"}')
            compare(findChild(card, "approval-heading").text, "Editor requests permission")
            panel.pendingApproval = Reactive.approvalRequest('{"event":"approval_request","tool":"Read"}')
            compare(findChild(card, "approval-heading").text, "Permission request")
            compare(findChild(card, "approval-details").text, "Read")
            for (const text of ['{"event":"idle"}', '{"event":"offline"}', '{', 'null']) {
                panel.pendingApproval = Reactive.approvalRequest('{"event":"approval_request"}')
                compare(findChild(card, "approval-details").text, "Details unavailable")
                panel.pendingApproval = Reactive.approvalRequest(text)
                verify(!card.visible)
            }
        }
    }
}
