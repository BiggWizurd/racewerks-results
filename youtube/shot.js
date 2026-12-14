const {chromium}=require('playwright');const list=require('./list.json');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});
for(const s of list){await p.goto('file://'+__dirname+'/'+s+'.html');await p.waitForLoadState('networkidle');await p.evaluate(()=>document.fonts.ready);await p.screenshot({path:'out/'+s+'.png'});}
await b.close();})();
