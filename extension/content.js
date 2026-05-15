// content.js — FlashGet Content Script
// Adds "Download with FlashGet" hover button on links

document.addEventListener("mouseover", (e) => {
  const link = e.target.closest("a[href]");
  if (!link) return;
  const href = link.href;
  if (!href || href.startsWith("javascript:") || href.startsWith("#")) return;

  // Only show for likely downloadable links
  const ext = href.split("?")[0].split(".").pop().toLowerCase();
  const downloadExts = ["zip","rar","7z","tar","gz","exe","msi","dmg",
    "mp4","mp3","mkv","avi","mov","flv","webm","m4v",
    "pdf","doc","docx","xls","xlsx","ppt","pptx",
    "jpg","jpeg","png","gif","webp","svg","iso","apk"];

  if (!downloadExts.includes(ext)) return;

  // Remove existing badge
  document.querySelectorAll(".fg-badge").forEach(b => b.remove());

  const badge = document.createElement("span");
  badge.className = "fg-badge";
  badge.textContent = "⬇ FlashGet";
  badge.style.cssText = `
    position:fixed; z-index:2147483647;
    background:#003319; color:#00e676;
    border:1px solid #00e676; border-radius:4px;
    font:bold 11px/1 'Courier New',monospace;
    padding:4px 10px; cursor:pointer;
    left:${e.clientX + 10}px; top:${e.clientY - 28}px;
    pointer-events:auto;
  `;
  badge.addEventListener("click", (ev) => {
    ev.preventDefault(); ev.stopPropagation();
    chrome.runtime.sendMessage({ action: "download", url: href });
    badge.textContent = "✔ Sent!";
    badge.style.color = "#fff";
    setTimeout(() => badge.remove(), 1500);
  });
  document.body.appendChild(badge);
  setTimeout(() => badge.remove(), 3000);
});
