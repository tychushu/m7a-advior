// Node-only tests for the draft ownership / readiness guard (M7A P0-A).
// Run: node GeminiForge-SR/tests/draft_guard_test.js
const assert = require("assert");
const {
  verbatimFingerprint,
  createDraftTracker,
  evaluateHealth,
  canAutoClearDraft,
  markSendAttempted,
  confirmSendReceipt,
  cancelRequest,
} = require("../extension/draft_guard.js");

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
  } catch (err) {
    console.error("FAIL " + name + "\n  " + err.message);
    process.exitCode = 1;
  }
}

const PAGE = { tabId: "tab-1", docId: "doc-1", convId: "conv-1", editorId: "editor-1" };

function makeDom(over) {
  return Object.assign({
    editor: true,
    editorText: "",
    generating: false,
    userActive: false,
    attachmentCount: 0,
    attachments: [],
    pending: false,
    draftOwner: "none",
  }, PAGE, over || {});
}

function makeTracker(over) {
  return createDraftTracker(Object.assign({
    reqId: "r1",
    tabId: PAGE.tabId,
    docId: PAGE.docId,
    convId: PAGE.convId,
    editorId: PAGE.editorId,
    epoch: 1,
    contentFingerprint: null,
    attachmentIds: [],
    insertedFromEmpty: true,
    terminated: false,
    sendAttempted: false,
    sendConfirmed: false,
    deadlineMs: 1000,
    inFlight: false,
  }, over || {}));
}

// 627-char synthetic plugin draft (does not copy any user text).
function syntheticDraft(len) {
  const unit = "[SR-ADV-r1] synthetic advisor payload ";
  let out = "";
  while (out.length < len) out += unit;
  return out.slice(0, len);
}

test("verbatimFingerprint preserves internal whitespace and newlines", () => {
  assert.strictEqual(verbatimFingerprint("a b\nc"), verbatimFingerprint("a b\nc"));
  assert.notStrictEqual(verbatimFingerprint("a b"), verbatimFingerprint("ab"));
  assert.notStrictEqual(verbatimFingerprint("a b"), verbatimFingerprint("a  b"));
  assert.notStrictEqual(verbatimFingerprint("a\nb"), verbatimFingerprint("a b"));
  assert.notStrictEqual(verbatimFingerprint("draft"), verbatimFingerprint("draft "));
  assert.notStrictEqual(verbatimFingerprint("draft"), verbatimFingerprint(" draft"));
  // canonical() would treat these as equal; the deletion fingerprint must not.
  assert.notStrictEqual(
    verbatimFingerprint("line one\nline two"),
    verbatimFingerprint("lineone linetwo"),
  );
});

test("G01: 627-char plugin draft, clicked once, unconfirmed timeout blocks resend", () => {
  const text = syntheticDraft(627);
  assert.strictEqual(text.length, 627);
  const tracker = makeTracker({ reqId: "r1", epoch: 1, contentFingerprint: verbatimFingerprint(text) });
  const dom = makeDom({ editorText: text, draftOwner: "plugin" });

  assert.strictEqual(evaluateHealth(dom, tracker).reason, "pending");
  assert.strictEqual(markSendAttempted(tracker, "r1", 1), true);
  assert.strictEqual(markSendAttempted(tracker, "r1", 1), false, "at most one click");
  assert.strictEqual(confirmSendReceipt(tracker, "r1", false), false, "no new user message");
  assert.strictEqual(cancelRequest(tracker, "r1", 1), true);
  assert.strictEqual(tracker.sendAttempted, true);

  const health = evaluateHealth(dom, tracker);
  assert.strictEqual(health.ready, false);
  assert.strictEqual(health.reason, "send_unknown");
  assert.strictEqual(health.pending, true);
  assert.strictEqual(canAutoClearDraft(dom, tracker), false, "never auto-clear after a send click");

  // 53 subsequent decision opportunities: no vision/send ready, no second click,
  // and no automatic deletion of the unknown-delivery draft.
  for (let i = 0; i < 53; i++) {
    assert.strictEqual(evaluateHealth(dom, tracker).ready, false);
    assert.strictEqual(canAutoClearDraft(dom, tracker), false);
    assert.strictEqual(markSendAttempted(tracker, "r1", 1), false);
  }

  // After a fresh healthy state only the new round is evaluated.
  const fresh = makeDom({ editorText: "" });
  const freshTracker = makeTracker({ reqId: "r2", epoch: 2 });
  assert.strictEqual(evaluateHealth(fresh, freshTracker).reason, "ok");
});

test("G02: user draft, spoofed prefix, edits and attachments are never auto-cleared", () => {
  // Pure user draft.
  const userDom = makeDom({ editorText: "my own draft", draftOwner: "user" });
  const userHealth = evaluateHealth(userDom, makeTracker());
  assert.strictEqual(userHealth.ready, false);
  assert.strictEqual(userHealth.reason, "draft_user");
  assert.strictEqual(userHealth.draft_owner, "user");
  assert.strictEqual(canAutoClearDraft(userDom, makeTracker()), false);

  // Spoofed [SR-ADV-...] prefix with no plugin ownership record.
  const spoof = makeDom({ editorText: syntheticDraft(627), draftOwner: "unknown" });
  const spoofHealth = evaluateHealth(spoof, createDraftTracker());
  assert.strictEqual(spoofHealth.ready, false);
  assert.strictEqual(spoofHealth.reason, "draft_unknown");
  assert.strictEqual(canAutoClearDraft(spoof, createDraftTracker()), false);

  // Same prefix and same length as a plugin draft but no matching fingerprint.
  const pluginText = syntheticDraft(627);
  const pluginTracker = makeTracker({
    contentFingerprint: verbatimFingerprint(pluginText),
    terminated: true,
  });
  const spoofSameLen = makeDom({ editorText: "[SR-ADV-r1] " + "x".repeat(627 - 12), draftOwner: "unknown" });
  assert.strictEqual(canAutoClearDraft(spoofSameLen, pluginTracker), false);

  // Plugin text edited by one character.
  const edited = pluginText.slice(0, 10) + "X" + pluginText.slice(11);
  const editedDom = makeDom({ editorText: edited, draftOwner: "unknown" });
  assert.strictEqual(evaluateHealth(editedDom, pluginTracker).reason, "draft_unknown");
  assert.strictEqual(canAutoClearDraft(editedDom, pluginTracker), false);

  // Single-space edit is still a mismatch (verbatim fingerprint, not canonical).
  const spaceDom = makeDom({ editorText: pluginText + " ", draftOwner: "unknown" });
  assert.notStrictEqual(verbatimFingerprint(pluginText + " "), pluginTracker.contentFingerprint);
  assert.strictEqual(evaluateHealth(spaceDom, pluginTracker).reason, "draft_unknown");
  assert.strictEqual(canAutoClearDraft(spaceDom, pluginTracker), false);

  // User attachment added to otherwise matching plugin draft.
  const attachedDom = makeDom({
    editorText: pluginText,
    attachmentCount: 1,
    attachments: [{ id: "user-attachment-1", owned: false }],
    draftOwner: "plugin",
  });
  const attachedHealth = evaluateHealth(attachedDom, pluginTracker);
  assert.strictEqual(attachedHealth.ready, false);
  assert.strictEqual(attachedHealth.reason, "draft_unknown");
  assert.strictEqual(attachedHealth.attachment_count, 1);
  assert.strictEqual(canAutoClearDraft(attachedDom, pluginTracker), false);

  // Pending upload is also not ready and not clearable.
  const pendingAttach = makeDom({
    editorText: pluginText,
    attachmentCount: 1,
    attachments: [{ id: "plugin-att-1", pending: true }],
  });
  assert.strictEqual(
    evaluateHealth(pendingAttach, makeTracker({
      contentFingerprint: verbatimFingerprint(pluginText),
      attachmentIds: ["plugin-att-1"],
    })).reason,
    "attachment_pending",
  );
  assert.strictEqual(canAutoClearDraft(pendingAttach, pluginTracker), false);
});

test("G03: stale cancel/receipt isolation never clears a newer request", () => {
  const oldText = syntheticDraft(40);
  const newText = "[SR-ADV-r2] newer plugin request";
  const tracker = makeTracker({
    reqId: "r2",
    epoch: 2,
    contentFingerprint: verbatimFingerprint(newText),
    insertedFromEmpty: true,
    terminated: false,
  });
  const dom = makeDom({ editorText: newText, draftOwner: "plugin" });

  assert.strictEqual(cancelRequest(tracker, "r1", 1), false, "old reqId ignored");
  assert.strictEqual(cancelRequest(tracker, "r2", 1), false, "old epoch ignored");
  assert.strictEqual(tracker.reqId, "r2");
  assert.strictEqual(tracker.epoch, 2);
  assert.strictEqual(tracker.terminated, false);
  assert.strictEqual(canAutoClearDraft(dom, tracker), false);

  assert.strictEqual(confirmSendReceipt(tracker, "r1", true), false, "old receipt ignored");
  assert.strictEqual(tracker.sendConfirmed, false);

  // Matching cancel terminates the current request, but ownership evidence is
  // kept until recovery/cleanup is verified.
  assert.strictEqual(cancelRequest(tracker, "r2", 2), true);
  assert.strictEqual(tracker.terminated, true);
  assert.strictEqual(tracker.contentFingerprint, verbatimFingerprint(newText));
  assert.strictEqual(evaluateHealth(dom, tracker).reason, "expired_owned_draft");
  assert.strictEqual(canAutoClearDraft(dom, tracker), true);

  // A late cancel for the old request still cannot disturb a subsequent one.
  const tracker3 = makeTracker({ reqId: "r3", epoch: 3, contentFingerprint: verbatimFingerprint(oldText) });
  assert.strictEqual(cancelRequest(tracker3, "r2", 2), false);
  assert.strictEqual(tracker3.terminated, false);
});

test("G04: send_unknown blocks duplicate click and late/old receipts do not confirm", () => {
  const text = syntheticDraft(80);
  const tracker = makeTracker({ reqId: "r4", epoch: 4, contentFingerprint: verbatimFingerprint(text) });
  const dom = makeDom({ editorText: text, draftOwner: "plugin" });

  assert.strictEqual(markSendAttempted(tracker, "r4", 4), true);
  assert.strictEqual(markSendAttempted(tracker, "r4", 4), false);
  assert.strictEqual(evaluateHealth(dom, tracker).reason, "send_unknown");

  // Old round receipt arriving late is ignored.
  assert.strictEqual(confirmSendReceipt(tracker, "r3", true), false);
  assert.strictEqual(evaluateHealth(dom, tracker).reason, "send_unknown");

  // The matching new user message confirms the current request.
  assert.strictEqual(confirmSendReceipt(tracker, "r4", true), true);
  assert.strictEqual(tracker.sendConfirmed, true);
  assert.strictEqual(tracker.inFlight, false);
  const after = evaluateHealth(makeDom({ editorText: "" }), tracker);
  assert.strictEqual(after.ready, true);
  assert.strictEqual(after.reason, "ok");
});

test("G05: preflight ok, then user starts typing before submit", () => {
  const emptyDom = makeDom({ editorText: "" });
  const emptyTracker = makeTracker({ reqId: null });
  const before = evaluateHealth(emptyDom, emptyTracker);
  assert.strictEqual(before.ready, true);
  assert.strictEqual(before.reason, "ok");

  const typedDom = makeDom({ editorText: "user started typing", draftOwner: "user" });
  const after = evaluateHealth(typedDom, emptyTracker);
  assert.strictEqual(after.ready, false);
  assert.strictEqual(after.reason, "draft_user");
  assert.strictEqual(canAutoClearDraft(typedDom, emptyTracker), false);

  // Plugin draft edited by the user before any send click also loses ownership.
  const pluginText = syntheticDraft(120);
  const tracker = makeTracker({ contentFingerprint: verbatimFingerprint(pluginText), inFlight: true });
  const userEdited = makeDom({ editorText: pluginText + "!", draftOwner: "unknown" });
  assert.strictEqual(evaluateHealth(userEdited, tracker).reason, "draft_unknown");
  assert.strictEqual(canAutoClearDraft(userEdited, tracker), false);
});

test("G06: generating clears to ready, but auto-clear needs every condition", () => {
  const text = syntheticDraft(100);
  const tracker = makeTracker({
    reqId: "r6",
    epoch: 6,
    contentFingerprint: verbatimFingerprint(text),
    terminated: true,
    insertedFromEmpty: true,
    sendAttempted: false,
    inFlight: false,
  });
  const baseDom = makeDom({ editorText: text, draftOwner: "plugin", generating: true });
  assert.strictEqual(evaluateHealth(baseDom, tracker).reason, "generating");
  assert.strictEqual(canAutoClearDraft(baseDom, tracker), false);

  const clearable = makeDom({ editorText: text, draftOwner: "plugin", generating: false });
  assert.strictEqual(evaluateHealth(clearable, tracker).reason, "expired_owned_draft");
  assert.strictEqual(canAutoClearDraft(clearable, tracker), true);

  // Each individual §3.2 condition is necessary.
  assert.strictEqual(canAutoClearDraft(Object.assign({}, clearable, { userActive: true }), tracker), false);
  assert.strictEqual(canAutoClearDraft(Object.assign({}, clearable, { generating: true }), tracker), false);
  assert.strictEqual(canAutoClearDraft(Object.assign({}, clearable, { tabId: "other-tab" }), tracker), false);
  assert.strictEqual(canAutoClearDraft(Object.assign({}, clearable, { convId: "other-conv" }), tracker), false);
  assert.strictEqual(canAutoClearDraft(clearable, Object.assign({}, tracker, { insertedFromEmpty: false })), false);
  assert.strictEqual(canAutoClearDraft(clearable, Object.assign({}, tracker, { inFlight: true })), false);
  assert.strictEqual(canAutoClearDraft(clearable, Object.assign({}, tracker, { sendAttempted: true })), false);
  assert.strictEqual(canAutoClearDraft(clearable, Object.assign({}, tracker, { terminated: false })), false);
  assert.strictEqual(canAutoClearDraft(
    Object.assign({}, clearable, { attachmentCount: 1, attachments: [{ id: "x", owned: false }] }),
    tracker,
  ), false);

  // Owned verified attachment may be cleared, and after clearing the editor
  // is healthy again.
  const ownedAttach = Object.assign({}, clearable, {
    attachmentCount: 1,
    attachments: [{ id: "plugin-att-9", owned: true }],
  });
  const ownedTracker = Object.assign({}, tracker, { attachmentIds: ["plugin-att-9"] });
  assert.strictEqual(canAutoClearDraft(ownedAttach, ownedTracker), true);
  const cleared = evaluateHealth(makeDom({ editorText: "" }), tracker);
  assert.strictEqual(cleared.ready, true);
  assert.strictEqual(cleared.reason, "ok");
});

if (passed) console.log("draft_guard.js: " + passed + " tests passed");
