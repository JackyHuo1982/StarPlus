const app = getApp();

Page({
  data: {
    webUrl: '',
  },

  onLoad(options) {
    const base = (app.globalData.webBaseUrl || 'http://127.0.0.1:18765').replace(/\/+$/, '');
    const userId = encodeURIComponent(options?.user_id || app.globalData.userId || 'guest');
    const token = app.globalData.token ? `&token=${encodeURIComponent(app.globalData.token)}` : '';
    const webUrl = `${base}/?source=miniprogram&user_id=${userId}${token}`;
    this.setData({ webUrl });
  },

  onWebLoad() {
    // H5 页面加载完成
  },

  onWebError(e) {
    wx.showToast({
      title: '页面加载失败，请检查服务地址与业务域名',
      icon: 'none',
      duration: 3000,
    });
    console.error('[StarPlus web-view] load error:', e?.detail);
  },

  onWebMessage(e) {
    // 接收来自 H5 页面 postMessage 的事件（如分享标题、导出提示等）
    const messages = e?.detail?.data || [];
    if (messages.length > 0) {
      this._lastMessage = messages[messages.length - 1];
    }
  },

  onShareAppMessage() {
    return {
      title: this._lastMessage?.title || 'StarPlus 1.0 · K12 智能拍照解题',
      path: '/pages/index/index',
    };
  },
});
