const fs = require('node:fs');
const {chromium} = require('playwright');
(async () => {
  const base = process.argv[2], reportDir = process.argv[3];
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
  const results=[];
  try {
    for (const screen of [{name:'mobile',width:390,height:844,dpr:2.75},{name:'desktop',width:1440,height:900,dpr:1},{name:'tablet',width:768,height:1024,dpr:2}]) {
      for (const mode of ['baseline','optimized']) {
        const context = await browser.newContext({viewport:{width:screen.width,height:screen.height},deviceScaleFactor:screen.dpr,isMobile:screen.name==='mobile',hasTouch:screen.name==='mobile'});
        // Do not send production analytics or other external traffic from this lab.
        await context.route('**/*', route=>route.request().url().startsWith(base+'/')?route.continue():route.abort());
        const page=await context.newPage();
        const failures=[];
        page.on('response',r=>{if(r.status()>=400)failures.push(r.status()+' '+r.url());});
        await page.goto(base+'/'+mode+'/',{waitUntil:'networkidle'});
        await page.screenshot({path:reportDir+'/'+screen.name+'-'+mode+'.png'});
        const first=await page.evaluate(()=>({width:document.documentElement.scrollWidth,images:[...document.images].map(i=>({src:i.currentSrc,role:i.closest('.home-feature-image,.home-site-post,.home-focus-image,.dossier-card-art,.dossier-thumb')?.className,width:Math.round(i.getBoundingClientRect().width),height:Math.round(i.getBoundingClientRect().height),naturalWidth:i.naturalWidth,loading:i.loading,loaded:i.complete&&i.naturalWidth>0})),resources:performance.getEntriesByType('resource').filter(r=>r.initiatorType==='img').map(r=>({url:r.name,bytes:r.encodedBodySize}))}));
        // Scroll all home cards, including the horizontally scrollable Dossier.
        for(const img of await page.locator('img').all()){
          await img.scrollIntoViewIfNeeded();
          await img.evaluate(i=>i.decode());
        }
        const all=await page.evaluate(()=>performance.getEntriesByType('resource').map(r=>({url:r.name,kind:r.initiatorType,bytes:r.encodedBodySize})));
        await page.evaluate(()=>window.scrollTo(0,0));
        await page.screenshot({path:reportDir+'/'+screen.name+'-'+mode+'-full.png',fullPage:true});
        if(failures.length) throw new Error(failures.join('\n'));
        const imageBytes=all.filter(r=>r.kind==='img').reduce((a,r)=>a+r.bytes,0);
        const pageBytes=all.reduce((a,r)=>a+r.bytes,0);
        const result={screen:screen.name,mode,first,imageBytes,pageBytes,all};
        results.push(result);
        console.log('PILOT_BROWSER '+JSON.stringify({screen:screen.name,mode,imageBytes,pageBytes,firstImageBytes:first.resources.reduce((a,r)=>a+r.bytes,0),layoutWidth:first.width,images:first.images}));
        await context.close();
      }
    }
  } finally {await browser.close();}
  fs.writeFileSync(reportDir+'/browser.json',JSON.stringify(results,null,2));
})().catch(e=>{console.error(e);process.exit(1)});
