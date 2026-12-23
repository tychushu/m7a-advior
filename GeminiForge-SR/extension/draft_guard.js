// Draft ownership and readiness guard for the Gemini web advisor (M7A P0-A).
// Kept DOM-free so it can run both in the extension and under plain Node tests.
// Zero dependencies. Loaded before content.js / usable via require().
(function (root) {
  "use strict";

  // Exact, whitespace-preserving fingerprint. Deliberately NOT canonical():
  // deleting a draft requires proving the text is verbatim what the plugin
  // inserted, including internal spaces and newlines.
  function verbatimFingerprint(text) {
    const s = typeof text === "string" ? text : String(text == null ? "" : text);
    let h1 = 0x811c9dc5;
    let h2 = 0x9e3779b9;
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      h1 ^= c;
      h1 = Math.imul(h1, 0x01000193) >>> 0;
      h2 ^= c + i;
      h2 = Math.imul(h2, 0x85ebca6b) >>> 0;
    }
    const hex = (n) => (n >>> 0).toString(16).padStart(8, "0");
    return "v1:" + s.length + ":" + hex(h1) + hex(h2);
  }

  function createDraftTracker(initial) {
    const base = {
      reqId: null,
      tabId: null,
      docId: null,
      convId: null,
      editorId: null,
      epoch: 0,
      contentFingerprint: null,
      attachmentIds: [],
      insertedFromEmpty: false,
      terminated: false,
      sendAttempted: false,
      sendConfirmed: false,
      deadlineMs: 0,
      inFlight: false,
    };
    const tracker = Object.assign(base, initial && typeof initial === "object" ? initial : {});
    if (!Array.isArray(tracker.attachmentIds)) tracker.attachmentIds = [];
    else tracker.attachmentIds = tracker.attachmentIds.slice();
    return tracker;
  }

  function samePageIdentity(domState, trackerState) {
    if (!domState || !trackerState) return false;
    if (trackerState.reqId == null || trackerState.reqId === "") return false;
    if (domState.tabId == null || trackerState.tabId == null || domState.tabId !== trackerState.tabId) return false;
    if (domState.docId == null || trackerState.docId == null || domState.docId !== trackerState.docId) return false;
    if (domState.convId == null || trackerState.convId == null || domState.convId !== trackerState.convId) return false;
    if (domState.editorId != null || trackerState.editorId != null) {
      if (domState.editorId == null || trackerState.editorId == null ||
          domState.editorId !== trackerState.editorId) return false;
    }
    return true;
  }

  function domAttachmentIds(domState) {
    if (!domState) return [];
    if (Array.isArray(domState.attachments)) {
      return domState.attachments.map((a) => {
        if (typeof a === "string") return a;
        if (a && typeof a === "object" && a.id != null) return String(a.id);
        return null;
      });
    }
    if (Array.isArray(domState.attachmentIds)) {
      return domState.attachmentIds.map((id) => (id == null ? null : String(id)));
    }
    return [];
  }

  function attachmentCount(domState) {
    if (!domState) return 0;
    if (typeof domState.attachmentCount === "number" && Number.isFinite(domState.attachmentCount)) {
      return Math.max(0, Math.trunc(domState.attachmentCount));
    }
    return domAttachmentIds(domState).length;
  }

  function attachmentsPending(domState) {
    if (!domState) return false;
    if (domState.attachmentPending === true || domState.uploading === true) return true;
    if (Array.isArray(domState.attachments)) {
      return domState.attachments.some((a) =>
        a && typeof a === "object" && (a.pending === true || a.uploading === true));
    }
    return false;
  }

  // True only when every attachment currently in the editor is proven to be
  // one registered by this plugin request. A user attachment or unknown count
  // can never satisfy this.
  function attachmentsAllOwned(domState, trackerState) {
    const count = attachmentCount(domState);
    if (count === 0) return true;
    if (attachmentsPending(domState)) return false;
    if (!trackerState || !Array.isArray(trackerState.attachmentIds)) return false;
    const owned = trackerState.attachmentIds.map((id) => String(id));
    if (owned.length !== count) return false;
    const ownedSet = new Set(owned);
    if (ownedSet.size !== owned.length) return false;
    const ids = domAttachmentIds(domState);
    if (ids.length !== count) return false;
    for (const id of ids) {
      if (id == null || !ownedSet.has(String(id))) return false;
    }
    if (Array.isArray(domState.attachments)) {
      for (const a of domState.attachments) {
        if (a && typeof a === "object" && (a.owned === false || a.foreign === true)) return false;
      }
    }
    return true;
  }

  function isPluginOwnedDraft(domState, trackerState) {
    if (!domState || !trackerState) return false;
    if (typeof domState.editorText !== "string" || domState.editorText.length === 0) return false;
    if (trackerState.insertedFromEmpty !== true) return false;
    if (typeof trackerState.contentFingerprint !== "string" || !trackerState.contentFingerprint) return false;
    if (!samePageIdentity(domState, trackerState)) return false;
    return verbatimFingerprint(domState.editorText) === trackerState.contentFingerprint;
  }

  function finishHealth(base, reason, retryAfterMs, ready) {
    base.ready = ready === true;
    base.reason = reason;
    base.retry_after_ms = retryAfterMs;
    if (reason === "pending" || reason === "send_unknown") base.pending = true;
    return base;
  }

  // Read-only health classification. Never mutates inputs. Reason codes are
  // exact: ok, editor_missing, draft_user, draft_unknown, expired_owned_draft,
  // attachment_pending, generating, send_unknown, pending.
  function evaluateHealth(domState, trackerState) {
    const dom = domState || {};
    const tr = trackerState || {};
    const editor = Boolean(dom.editor);
    const generating = Boolean(dom.generating);
    const count = attachmentCount(dom);
    const sendUnknown = Boolean(tr.sendAttempted) && !Boolean(tr.sendConfirmed);
    const pending = Boolean(dom.pending) || Boolean(tr.inFlight) || sendUnknown;
    const text = typeof dom.editorText === "string" ? dom.editorText : "";
    const hasText = text.length > 0;
    const pluginOwned = hasText && isPluginOwnedDraft(dom, tr);
    let owner = "none";
    if (hasText) {
      if (pluginOwned) owner = "plugin";
      else if (dom.draftOwner === "user" || dom.userDraft === true) owner = "user";
      else owner = "unknown";
    }
    const ownedAttachments = attachmentsAllOwned(dom, tr);
    const pendingAttachment = attachmentsPending(dom);

    const base = {
      ready: false,
      reason: "ok",
      editor,
      draft_owner: owner,
      generating,
      attachment_count: count,
      pending,
      retry_after_ms: 0,
    };

    if (!editor) return finishHealth(base, "editor_missing", 2000, false);
    // A clicked-but-unconfirmed send is always unknown: no second click, no
    // Enter retry, and no auto-clear even if the editor text still matches.
    if (sendUnknown) return finishHealth(base, "send_unknown", 0, false);
    if (hasText && !pluginOwned) {
      // Any text that cannot be proven to be this request's verbatim plugin
      // draft is a user draft or unknown ownership, even while a tracker says
      // a request is in flight.
      if (owner === "user") return finishHealth(base, "draft_user", 0, false);
      return finishHealth(base, "draft_unknown", 0, false);
    }
    if (count > 0) {
      if (pendingAttachment) return finishHealth(base, "attachment_pending", 1000, false);
      if (!ownedAttachments) {
        base.draft_owner = "unknown";
        return finishHealth(base, "draft_unknown", 0, false);
      }
    }
    if (generating) return finishHealth(base, "generating", 2000, false);
    if (dom.pending === true || (tr.inFlight && !tr.terminated)) {
      return finishHealth(base, "pending", 1000, false);
    }
    if (hasText) {
      if (tr.terminated) return finishHealth(base, "expired_owned_draft", 2000, false);
      return finishHealth(base, "pending", 1000, false);
    }
    if (count > 0) {
      // Attachments remain with no text. They are owned/verified here, but the
      // draft still has to be settled before the page is ready.
      if (tr.terminated) return finishHealth(base, "expired_owned_draft", 2000, false);
      return finishHealth(base, "pending", 1000, false);
    }
    return finishHealth(base, "ok", 0, true);
  }

  // Auto-clear is permitted ONLY when every §3.2 condition holds at once.
  // A matching "[SR-ADV-...]" prefix or the same character count is never
  // sufficient; the exact verbatim fingerprint must match.
  function canAutoClearDraft(domState, trackerState) {
    const dom = domState || {};
    const tr = trackerState || {};
    if (!dom.editor) return false;
    if (!samePageIdentity(dom, tr)) return false;
    if (tr.insertedFromEmpty !== true) return false;
    if (tr.terminated !== true) return false;
    if (typeof dom.editorText !== "string" || dom.editorText.length === 0) return false;
    if (typeof tr.contentFingerprint !== "string" || !tr.contentFingerprint) return false;
    if (verbatimFingerprint(dom.editorText) !== tr.contentFingerprint) return false;
    if (dom.userActive === true) return false;
    if (dom.draftOwner === "user" || dom.userDraft === true) return false;
    if (dom.generating === true) return false;
    if (tr.inFlight === true) return false;
    if (tr.sendAttempted === true) return false;
    if (attachmentsPending(dom)) return false;
    if (!attachmentsAllOwned(dom, tr)) return false;
    return true;
  }

  // At most one click per request/epoch. Returns true only for the first call
  // that records the attempt.
  function markSendAttempted(tracker, reqId, epoch) {
    if (!tracker || tracker.reqId == null || tracker.reqId === "" || tracker.reqId !== reqId) return false;
    if (epoch != null && tracker.epoch !== epoch) return false;
    if (tracker.sendAttempted === true) return false;
    if (tracker.terminated === true) return false;
    tracker.sendAttempted = true;
    tracker.inFlight = true;
    return true;
  }

  // Receipt is only accepted for the matching request and only when a new
  // user message for this round was actually found. A late receipt for an old
  // request id never confirms the current one.
  function confirmSendReceipt(tracker, reqId, matchedNewUserMsg) {
    if (!tracker || tracker.reqId == null || tracker.reqId === "" || tracker.reqId !== reqId) return false;
    if (!matchedNewUserMsg) return false;
    if (tracker.sendAttempted !== true) return false;
    tracker.sendConfirmed = true;
    tracker.inFlight = false;
    return true;
  }

  // Cancel is scoped to reqId + epoch. A late cancel for an older request or
  // epoch is ignored and must not clear or terminate a newer request.
  function cancelRequest(tracker, reqId, epoch) {
    if (!tracker || tracker.reqId == null || tracker.reqId === "" || tracker.reqId !== reqId) return false;
    if (epoch != null && tracker.epoch !== epoch) return false;
    tracker.terminated = true;
    tracker.inFlight = false;
    return true;
  }

  const api = {
    verbatimFingerprint,
    createDraftTracker,
    evaluateHealth,
    canAutoClearDraft,
    markSendAttempted,
    confirmSendReceipt,
    cancelRequest,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.__gfDraftGuard = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
