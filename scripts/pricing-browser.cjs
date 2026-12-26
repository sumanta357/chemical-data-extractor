// Offline Chromium QA. Run against the disposable pilot fixture only.
const {chromium}=require('./core');
const assert=require('node:assert/strict');
const site='http://127.0.0.1:10000';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.BROWSER_PATH||(process.env.PLAYWRIGHT_BROWSERS_PATH?undefined:'/qa/browser/chrome-linux/headless_shell'),args:['--disable-dev-shm-usage']});
 try {
  for (const width of [390,1360]) for(const colorScheme of ['light','dark']){
   const page=await browser.newPage({viewport:{width,height:900},colorScheme});
   page.setDefaultTimeout(10000);
   const errors=[];
   page.on('pageerror',e=>errors.push(e.name));
   await page.route('**/*',r=>r.request().url().startsWith(site+'/')?r.continue():r.abort());
   const loader='https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8239059612529621';
   let requests=0;
   await page.route(url=>url.href===loader,route=>{
     requests++;
     return route.fulfill({contentType:'application/javascript',headers:{'access-control-allow-origin':'*'},
       body:'window.testPublisherLoads=(window.testPublisherLoads||0)+1'});
   });
   await page.goto(site+'/');
   assert.equal(requests,1);
   assert.equal(await page.evaluate(()=>window.testPublisherLoads),1);
   const info=page.getByRole('navigation',{name:'Site information'});
   const policy=info.getByRole('link',{name:'Privacy Policy'});
   await policy.focus();
   await page.keyboard.press('Enter');
   await page.waitForURL('**/privacy/');
   await page.getByRole('heading',{name:'Privacy Policy',exact:true}).waitFor();
   await page.getByRole('link',{name:'Cookies and ads'}).click();
   await page.waitForURL('**/privacy/#storage');
   await page.getByText('Cookies, browser storage and advertising').waitFor();
   const fits=async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),page.url());
   await fits();
   await info.getByRole('link',{name:'Contact'}).click();
   await page.getByRole('link',{name:'support@insilicofusion.in'}).waitFor();
   await fits();
   await info.getByRole('link',{name:'About'}).click();
   await page.getByRole('heading',{name:'About Chemical Data Extractor'}).waitFor();
   await fits();
   for(const [slug,title] of [['compound-search','Trace an aspirin record'],['assay-comparison','Compare assay measurements']]){
     await info.getByRole('link',{name:'Research guides'}).click();
     await page.getByRole('heading',{name:'Research guides and downloads'}).waitFor();
     await fits();
     await page.getByRole('link',{name:new RegExp(title)}).click();
     await page.waitForURL('**/resources/'+slug+'/');
     await page.getByRole('heading',{name:title,exact:true}).waitFor();
     await fits();
     if((width===390&&colorScheme==='dark')||(width===1360&&colorScheme==='light'))
       await page.screenshot({path:'/out/'+slug+'-'+width+'.png',fullPage:true});
   }
   await page.getByRole('link',{name:/Chemical Data Extractor.*home/}).click();
   await page.waitForURL(site+'/');
   console.log('PASS public navigation, privacy and guides',width,colorScheme);
   const pricing=page.getByRole('link',{name:'Pricing',exact:true}).first();
   await pricing.focus();
   await page.keyboard.press('Enter');
   await page.waitForURL('**/pricing/');
   await page.getByText('Lab Pilot',{exact:true}).first().waitFor();
   const text=await page.locator('main').innerText();
   for(const label of ['Free','Single Search','₹49','₹2,999','Not included','No automatic renewal','onboarding call']) assert.ok(text.includes(label),label);
   assert.ok(!text.includes('Professional'));
   assert.equal(await page.locator('article').count(),3);
   assert.equal(await page.locator('article').last().locator('dd').first().innerText(),'7');
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await page.screenshot({path:'/out/pricing-'+width+'-'+colorScheme+'.png',fullPage:true});
   const free=page.getByRole('button',{name:'Create free account'}).first();
   await free.focus();
   await page.keyboard.press('Enter');
   await page.getByRole('dialog').waitFor();
   await page.keyboard.press('Escape');
   await page.getByRole('dialog').waitFor({state:'hidden'});
   assert.ok(await free.evaluate(el=>el===document.activeElement));
   await page.goto(site+'/#pricing');
   await page.waitForURL('**/pricing/');
   await page.getByText('Lab Pilot',{exact:true}).first().waitFor();
   const beforePrivate=requests;
   await page.goto(site+'/reset-password/?error=expired');
   await page.getByRole('alert').first().waitFor();
   assert.equal(await page.locator('input[type=password]').count(),0);
   await page.goto(site+'/admin/academics/');
   await page.getByText('Owner session required.',{exact:false}).waitFor();
   assert.equal(await page.locator('table').count(),0);
   assert.equal(requests,beforePrivate,'Third-party tag requested on recovery or admin');
   for(const path of ['/confirm-email/','/?code=fixture','/?confirmed=1','/#access_token=fixture','/missing-page/']){
     await page.goto(site+path);
     if (path.startsWith('/?') || path.startsWith('/#')) {
       await page.waitForLoadState('networkidle');
       await page.getByRole('heading',{name:'What are you investigating?'}).waitFor();
     }
     assert.equal(await page.evaluate(()=>window.testPublisherLoads||0),0,path);
   }
   await page.goto(site+'/');
   assert.equal(await page.evaluate(()=>window.testPublisherLoads),1);
   console.log('PASS isolated AdSense loader and sensitive page restrictions',width,colorScheme);
   await page.waitForLoadState('networkidle');
   await page.getByRole('heading',{name:'What are you investigating?'}).waitFor();
   await fits();
   assert.equal(await page.locator('html').getAttribute('data-theme'),colorScheme);
   await page.screenshot({path:'/out/landing-'+width+'-'+colorScheme+'.png',fullPage:true});
   if(width===390) {
     await page.setViewportSize({width:320,height:800});
     await fits();
     const title=await page.locator('.introCopy h1').boundingBox();
     const model=await page.locator('.modelStage').boundingBox();
     assert.ok(title.x+title.width<=model.x+10,'Text overlaps aspirin');
     await page.setViewportSize({width,height:900});
   }
   const btn=name=>page.getByRole('button',{name,exact:true});
   const keyClick=async el=>{await el.focus();await page.keyboard.press('Enter')};
   let submitted=0;
   page.on('request',r=>{if(r.method()==='POST' && r.url().startsWith(site+'/api/')) submitted++});
   const query=page.getByRole('textbox',{name:'Query',exact:true});
   await keyClick(btn('Aspirin'));
   assert.equal(await query.inputValue(),'Aspirin');
   assert.equal(await btn('Ligand').getAttribute('aria-pressed'),'true');
   assert.ok(await query.evaluate(el=>el===document.activeElement));
   await btn('Find molecules').click();
   assert.equal(await query.inputValue(),'Aspirin');
   await btn('EGFR').click();
   assert.equal(await query.inputValue(),'EGFR');
   assert.equal(await btn('Protein').getAttribute('aria-pressed'),'true');
   await keyClick(page.locator('.depthToggle'));
   await page.getByRole('button',{name:/^2-hop/}).click();
   await fits();
   await keyClick(page.locator('.depthToggle'));
   assert.match(await page.locator('.depthToggle').innerText(),/2 hops/);
   await keyClick(page.locator('.askToggle'));
   await page.locator('#workspace-analyst:visible').waitFor();
   await fits();
   await keyClick(page.locator('.askToggle'));
   await page.emulateMedia({reducedMotion:'reduce'});
   const coords=()=>page.locator('.demoCanvas circle').first().getAttribute('cx');
   const position=await coords();
   await keyClick(btn('Rotate aspirin model'));
   await page.waitForFunction(x=>document.querySelector('.demoCanvas circle').getAttribute('cx')!==x,position);
   assert.equal(await page.locator('.modelDemo').evaluate(e=>getComputedStyle(e).animationName),'none');
   assert.equal(submitted,0,'Research controls should not start a query without submission');
   await page.emulateMedia({reducedMotion:'no-preference'});
   const play=page.getByRole('button',{name:/Watch a two-hop search/});
   await keyClick(play);
   await page.getByRole('dialog',{name:/Aspirin and Tubulin/}).waitFor();
   const video=page.locator('video').first();
   await page.waitForFunction(()=>document.querySelector('video')?.currentTime>0.1);
   await video.evaluate(v=>{v.textTracks[0].mode='showing'});
   await page.waitForFunction(()=>document.querySelector('video').textTracks[0].cues?.length===25);
   await page.keyboard.press('Escape');
   await page.getByRole('dialog').waitFor({state:'hidden'});
   await page.waitForFunction(()=>document.querySelector('video').paused);
   assert.ok(await play.evaluate(el=>el===document.activeElement));
   console.log('PASS landing, examples, depth, analyst, reduced motion, rotation and focus',width,colorScheme);
   assert.deepEqual(errors,[]);
   console.log('PASS',width,colorScheme,'pricing, keyboard, recovery denial, Academy denial, film and captions');
   await page.close();
  }
 } finally {await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,350));process.exitCode=1});
