// Offline contract test. A real WeChat session still needs its approved HTTPS origin.
const assert = require('node:assert/strict');
const settings = require('./miniprogram/config.js');
const file = require.resolve('./miniprogram/pages/study/index.js');
let hidden = 0;
global.wx = {hideShareMenu(){hidden++}};
for (const [origin, expected] of [
  ['', ''], ['http://example.org', ''], ['https://example.org?token=123', ''],
  ['https://example.org/path', ''], ['https://example.org/', 'https://example.org/']
]) {
  settings.origin = origin;
  delete require.cache[file];
  let page;
  global.Page = p => {page=p; p.setData=d=>Object.assign(p.data,d)};
  require(file);
  page.onLoad({url:'https://untrusted.example'});
  assert.equal(page.data.url,expected);
  page.onShow();
  if (expected) {
    page.onError();
    assert.equal(page.data.url,'');
    assert.equal(page.data.retry,true);
    page.openStudent();
    assert.equal(page.data.url,expected);
  }
}
assert.equal(hidden,5);
console.log("Mini-program page contract PASS");
