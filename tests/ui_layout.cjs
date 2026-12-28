// Run against a local app with Playwright and Chrome. Reads only, no saved user data or model requests.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {chromium} = require("playwright");

async function run() {
  const port = Number(process.argv[2] || 8765);
  const browser = await chromium.launch({channel:"chrome",headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1354,height:606}});
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror",e=>errors.push(e.message));
    await page.route("**/api/**", async route => {
      assert.equal(route.request().method(),"GET");
      const url = new URL(route.request().url());
      if (url.pathname !== "/api/workspace") return route.continue();
      const turn = {result:{question:"计算均值", reply:"已计算。\n\\[ \\bar{x}=\\frac{1}{n}\\sum_i x_i \\]\n",
        model:"offline",status:"完成",seconds:0.2,steps:[]},versions:{}};
      return route.fulfill({json:{datasets:[],course:[],conversations:[{
        id:"layout",title:"长公式回归检查",draft:"",datasets:[],turns:Array(22).fill(turn)
      }]}});
    });
    await page.goto("http://127.0.0.1:"+port+"/?workspace=research#analysis");
    await page.locator(".katex-mathml").first().waitFor({state:"attached"});
    for (const [width,height] of [[1354,606],[1280,720],[1024,768],[812,375],[568,320],[390,844],[320,568]]) {
      await page.setViewportSize({width,height});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      const info = await page.evaluate(()=>{
        const root=document.scrollingElement, chat=document.querySelector("#chat-scroll");
        const send=document.querySelector("#send").getBoundingClientRect();
        return {width:root.scrollWidth, height:root.scrollHeight, visible:chat.clientHeight, send:send.bottom,
          scrollable:chat.scrollHeight>chat.clientHeight};
      });
      assert.equal(info.width,width);
      assert.equal(info.height,height);
      assert.ok(info.scrollable && info.visible>60 && info.send<=height,JSON.stringify(info));
    }
    await page.locator("#chat-scroll").evaluate(e=>e.scrollTop=0);
    await page.click("#latest-turn");
    assert.ok(await page.locator("#chat-scroll").evaluate(e=>e.scrollHeight-e.clientHeight-e.scrollTop < 2));
    await page.click("#guide-open");
    assert.equal(await page.locator("#guide-list button").count(),12);
    await page.fill("#guide-search","备份");
    assert.match(await page.locator("#guide-text h3").innerText(),/备份/);
    const [file]=await Promise.all([page.waitForEvent("download"),page.click("#guide-download")]);
    const normalize = s=>s.replaceAll("\r\n","\n");
    assert.equal(normalize(fs.readFileSync(await file.path(),"utf8")),
      normalize(fs.readFileSync(path.join(__dirname,"../docs/guide.md"),"utf8")));
    await page.keyboard.press("Escape");
    await page.click("[data-page=course]");
    await page.click("[data-course-tab=bank]");
    await page.fill("#bank-search"," q7 ");
    assert.equal(await page.locator("[data-task]").count(),1);
    await page.click("[data-task=Q7]");
    await page.waitForSelector("#copy-task");
    await page.fill("#bank-search","Q88");
    assert.equal(await page.locator("#copy-task").count(),0);
    await page.click("[data-page=analysis]");
    assert.equal(await page.evaluate(()=>window.scrollY),0);
    assert.deepEqual(errors,[]);
    console.log("OK: 7 viewports, long math, scrolling, search, guide download, tab transitions");
  } finally {
    await browser.close();
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
