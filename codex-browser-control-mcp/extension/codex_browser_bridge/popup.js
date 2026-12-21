async function update() {
  const element = document.getElementById('state');
  try {
    const {ready} = await chrome.runtime.sendMessage('status');
    element.textContent = ready ? '已连接本机服务' : '等待本机服务，请打开已配置的客户端。';
  } catch { element.textContent = '请重新加载扩展。'; }
}
update();
setInterval(update, 2000);
