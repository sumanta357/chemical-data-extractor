// Use only with fixture-evidence.py in the same isolated network namespace.
const assert=require('node:assert/strict');
const {chromium}=require('./core');
const host='http://127.0.0.1:10000';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.BROWSER_PATH||(process.env.PLAYWRIGHT_BROWSERS_PATH?undefined:'/qa/browser/chrome-linux/headless_shell'),args:['--disable-dev-shm-usage']});
 try{
  for (const [width,kind] of [[1360,'ligand'],[390,'protein']]) {
   const p=await browser.newPage({viewport:{width,height:920},colorScheme:width===390?'dark':'light'});
   p.setDefaultTimeout(9000);
   const errors=[];
   p.on('pageerror',e=>errors.push(e.name));
   await p.route('**/*',r=>r.request().url().startsWith(host+'/')?r.continue():r.abort());
   let sent, patentRequests=0;
   await p.route('**/api/health',r=>r.fulfill({json:{analyst_configured:true}}));
   await p.route('**/api/analyze',r=>{
     sent=r.request().postDataJSON();
     return r.fulfill({json:{analysis:'Fixture feedback'}});
   });
   await p.route('**/api/search/*/patents',r=>++patentRequests===1?r.fulfill({status:500}):r.continue());
   await p.goto(host+'/pricing/');
   await p.getByText('3 free',{exact:true}).waitFor();
   await p.getByText('1 paid',{exact:true}).waitFor();
   await p.getByText('One extra search · No expiry',{exact:true}).waitFor();
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await p.screenshot({path:'/out/credits-'+width+'.png',fullPage:true});
   console.log('PASS separate free and paid balances',width);
   await p.goto(host+'/');
   const button=name=>p.getByRole('button',{name,exact:true}).first();
   const section=p.locator('section.assays').filter({hasText:'Assay evidence'}).first();
   const open=async label=>{
     const id=label==='ligand'?'abcdef01':'abcdef02';
     await p.getByText('History',{exact:true}).filter({visible:true}).first().click();
     await Promise.all([p.waitForResponse(r=>r.url()===host+'/api/search/'+id&&r.ok()),
       p.locator('button:visible').filter({hasText:'Fixture '+label}).first().click()]);
     await p.locator('#tab-evidence:visible').waitFor();
     assert.equal(await p.locator('#tab-evidence').count(),1,'Prior run still mounted');
     const [evidence]=await Promise.all([p.waitForResponse(r=>r.url().endsWith('/'+id+'/evidence')&&r.ok()),
       p.locator('#tab-evidence:visible').click()]);
     console.log('Opening',label,'persisted rows',(await evidence.json()).saved?.indices?.length||0);
     await section.getByText(/73 matching/).waitFor();
   };
   await open(kind);
   const select=section.locator('select').first();
   const rowcount=async n=>assert.equal(await section.locator('tbody tr').count(),n);
   await rowcount(60);
   await p.locator('#tab-patents').click();
   await Promise.all([p.waitForResponse(r=>r.url().endsWith('/patents')&&r.ok()),button('Retry patent lookup').click()]);
   await p.locator('#tab-evidence').click();
   await section.getByLabel('Evidence quality').selectOption('citation');
   await rowcount(0);
   await section.getByLabel('Evidence quality').selectOption('exact');
   await rowcount(60);
   await section.getByLabel('Evidence quality').selectOption('');
   const check=section.getByRole('checkbox').first();
   await check.check();
   const notes=section.getByLabel('Private notes');
   await notes.fill('Do not share');
   await p.getByText('History',{exact:true}).filter({visible:true}).first().click();
   await p.getByRole('button',{name:'Search',exact:true}).first().click();
   assert.equal(await notes.inputValue(),'Do not share');
   assert.ok(await check.isChecked());
   await section.getByText('Analyze selected evidence',{exact:false}).first().click();
   const prompt=await section.locator('pre').innerText();
   assert.ok(prompt.includes('Citation')&&!/SMILES|Do not share|Fixture (protein|ligand)/.test(prompt));
   assert.equal(sent,undefined);
   await button('Send reviewed selection to external AI').click();
   await section.getByText('Fixture feedback').waitFor();
   assert.deepEqual(sent,{prompt});
   await check.uncheck();
   await notes.fill('');
   console.log('PASS',kind,'History retains draft, quality filters, patent retry, consent and exact AI payload');
   await select.selectOption({index:1});
   await button('Select all matching').click();
   await section.getByText(/65 matching.*65 selected/).waitFor();
   await select.selectOption({index:2});
   await rowcount(8);
   await section.getByRole('checkbox').first().check();
   await button('Selected only').click();
   await section.getByText(/8 matching.*66 selected/).waitFor();
   await button('Show more').click();
   await rowcount(66);
   const sort=section.locator('th button').filter({hasText:/^Value /});
   await sort.click();
   assert.equal(await section.getByRole('checkbox').first().getAttribute('aria-label'),'Select measurement 1');
   await sort.click();
   assert.equal(await section.getByRole('checkbox').first().getAttribute('aria-label'),'Select measurement 66');
   async function download(text,file){
     const [dl]=await Promise.all([p.waitForEvent('download'),section.getByRole('button',{name:text}).first().click()]);
     await dl.saveAs('/out/qa-'+kind+'-'+file+'.xlsx');
   }
   await download(/Download selected rows/,'selected');
   await download(/Download filtered results/,'filtered');
   await section.getByLabel('Project',{exact:true}).fill('Test project');
   let resume,seen;
   const gate=new Promise(r=>resume=r), started=new Promise(r=>seen=r);
   await p.route('**/shortlist',async r=>{
     const result=await r.fetch();
     seen();await gate;
     await r.fulfill({response:result});
   });
   await button('Save shortlist').click();await Promise.race([started,p.waitForTimeout(8000).then(()=>{throw Error('missing save')})]);
   await section.getByLabel('Private notes').fill('Edited during save');
   await section.getByRole('checkbox').first().press('Space');
   resume();
   await section.getByText(/newer edits are unsaved/).waitFor();
   await download(/Download saved shortlist/,'saved');
   await button('Replace saved shortlist').click();
   await section.getByText('Saved privately.',{exact:true}).waitFor();
   await download(/Download saved shortlist/,'updated');
   await button('Clear selection').click();
   await rowcount(0);
   assert.ok(await section.getByRole('button',{name:/Download selected rows/}).isDisabled());
   await button('All records').click();
   await rowcount(8);
   await p.reload();
   await open(kind);
   await section.getByText(/65 selected/).waitFor();
   assert.equal(await section.getByLabel('Private notes').inputValue(),'Edited during save');
   await section.scrollIntoViewIfNeeded();
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await section.screenshot({path:'/out/evidence-'+width+'.png'});
   await button('Clear selection').click();
   await open(kind==='ligand'?'protein':'ligand');
   const n=kind==='ligand'?0:65;
   const summary=section.locator('p[aria-live="polite"]').first();
   assert.ok((await summary.textContent()).includes('· '+n+' selected'),await summary.textContent());
   assert.deepEqual(errors,[]);
   console.log('PASS',kind,width,'bulk, hidden, sort, download, delayed save, reload, run change');
   await p.close();
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,900));process.exitCode=1});
