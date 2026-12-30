// StarPlus 1.0 微信小程序 <web-view> 壳工程入口
App({
  globalData: {
    // 生产环境请替换为已在微信公众平台配置业务域名的 HTTPS 地址
    // 本地微信开发者工具勾选“不校验合法域名”时可使用 http://127.0.0.1:18765
    webBaseUrl: 'http://127.0.0.1:18765',
    userId: 'wx_student_demo',
    token: '',
  },

  onLaunch() {
    // 可在此接入 wx.login() 换取服务端会话令牌，切勿在前端硬编码敏感密钥
    const savedUser = wx.getStorageSync('sp_wx_user_id');
    if (savedUser) {
      this.globalData.userId = savedUser;
    }
  },
});
