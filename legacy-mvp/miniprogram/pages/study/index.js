const {origin} = require('../../config.js')
Page({
  data: {url: '', message: '待配置学生端业务域名', retry: false},
  onLoad() {
    this.openStudent()
  },
  openStudent() {
    if (!/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\/?$/i.test(origin)) return
    this.setData({url: origin.replace(/\/$/, '') + '/', retry: false})
  },
  onShow() {
    wx.hideShareMenu()
  },
  onError() {
    this.setData({url: '', message: '无法加载学生端，请检查网络和业务域名设置。', retry: true})
  }
})
