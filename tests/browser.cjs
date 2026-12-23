const assert = require("node:assert/strict");
const { mkdtemp, rm } = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

(async () => {
  const profile = await mkdtemp(path.join(os.tmpdir(),"pocket-chromium-"));
  const origin = "http://127.0.0.1:"+Number(process.env.TEST_PORT);
  let ctx;
  const open = () => chromium.launchPersistentContext(profile,{
    executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
    headless:true, viewport:{width:390,height:844},isMobile:true,hasTouch:true,
    args:["--no-sandbox","--disable-dev-shm-usage","--no-proxy-server"]
  });
  async function ready(page,text) {
    await page.getByRole("status").filter({hasText:text}).waitFor({timeout:30000});
  }
  try {
    ctx=await open();
    let main=ctx.pages()[0];
    await main.goto(origin);
    await ready(main,"Local note ready.");
    assert.equal(await main.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
    await ctx.setOffline(true);
    await main.getByLabel("Note",{exact:true}).fill("A browser draft, saved offline.");
    await main.getByRole("button",{name:"Save draft",exact:true}).click();
    await ready(main,"Draft saved on this device.");
    await main.getByRole("button",{name:"Sync",exact:true}).click();
    await ready(main,"Offline. Draft kept on this device.");
    await ctx.close();
    ctx=await open();
    main=ctx.pages()[0];
    await main.goto(origin);
    await ready(main,"Saved draft is available offline.");
    assert.equal(await main.getByLabel("Note",{exact:true}).inputValue(),"A browser draft, saved offline.");
    assert.equal(await main.getByLabel("Fixture token").inputValue(),"");
    await main.getByLabel("Fixture token").fill(process.env.TEST_A);
    await main.getByRole("button",{name:"Sync",exact:true}).click();
    await ready(main,"Synced with the local fixture.");
    const check=await main.evaluate(()=>JSON.parse(localStorage.getItem("tl-pocket-state-1")));
    assert.equal(check.note.revision,1);
    assert.equal(check.draft,null);
    assert.equal(JSON.stringify(check).includes(process.env.TEST_A),false);
    await main.getByRole("button",{name:"Camera",exact:true}).click();
    await ready(main,"Permission refused. No device API was invoked.");
    console.log(JSON.stringify({status:"PASS",mobile_viewport:390,offline_browser_restart:true,revision:1,permission:"refused"}));
  } finally {
    if(ctx) await ctx.close();
    await rm(profile,{recursive:true,force:true});
  }
})().catch(err=>{console.error(err); process.exitCode=1;});
