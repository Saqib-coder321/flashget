document.getElementById("btn").addEventListener("click", () => {
  const url = document.getElementById("url").value.trim();
  const status = document.getElementById("status");
  if (!url) {
    status.textContent = "Paste a URL first!";
    status.className = "status err";
    return;
  }
  chrome.runtime.sendMessage({ action: "download", url }, (res) => {
    status.textContent = "✔ Sent to FlashGet!";
    status.className = "status ok";
    document.getElementById("url").value = "";
    setTimeout(() => { status.textContent = ""; status.className = "status"; }, 2000);
  });
});

// Allow pressing Enter
document.getElementById("url").addEventListener("keydown", (e) => {
  if (e.key === "Enter") document.getElementById("btn").click();
});
