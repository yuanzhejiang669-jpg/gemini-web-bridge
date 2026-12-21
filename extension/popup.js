async function update() {
  const state = document.getElementById('state');
  const hint = document.getElementById('hint');
  try {
    const {ready} = await chrome.runtime.sendMessage('status');
    state.className = ready ? 'up' : '';
    state.textContent = ready ? '已连接本机服务' : '等待本机服务';
    hint.textContent = ready ? '连接正常。请在客户端运行 gemini_status 确认账号。' :
      '打开 Gemini 并登录，然后让 Codex 或 Antigravity 运行 gemini_status。空闲时断开属正常现象。';
  } catch {
    state.textContent = '请重新加载扩展';
  }
}
update();
setInterval(update, 1500);
