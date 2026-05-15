// background.js — FlashGet Chrome Extension

// Create right-click context menu
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "flashget-download",
    title: "Download with FlashGet",
    contexts: ["link", "video", "audio", "image"]
  });
});

// Handle right-click menu click
chrome.contextMenus.onClicked.addListener((info, tab) => {
  const url = info.linkUrl || info.srcUrl || info.pageUrl;
  if (url) sendToFlashGet(url);
});

// Handle messages from content script or popup
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.action === "download" && msg.url) {
    sendToFlashGet(msg.url);
    sendResponse({ ok: true });
  }
});

// Intercept download events and redirect to FlashGet
chrome.downloads.onCreated.addListener((item) => {
  if (item.url && !item.url.startsWith("blob:") && !item.url.startsWith("data:")) {
    chrome.downloads.cancel(item.id);
    sendToFlashGet(item.url);
  }
});

function sendToFlashGet(url) {
  // Send URL to local FlashGet app via native TCP socket (through fetch to local server)
  fetch("http://127.0.0.1:59876", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url: url })
  }).catch(() => {
    // FlashGet app might not be running — open it
    chrome.notifications && chrome.notifications.create({
      type: "basic",
      iconUrl: "icon48.png",
      title: "FlashGet",
      message: "FlashGet app is not running. Please open it first."
    });
  });
}
