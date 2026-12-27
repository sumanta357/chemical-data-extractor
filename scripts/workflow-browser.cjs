// Disposable browser regression in the same network-none namespace as fixture-evidence.py.
const assert=require('node:assert/strict'), {chromium}=require('./core');
const host='http://127.0.0.1:10000';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.BROWSER_PATH||undefined,args:['--disable-dev-shm-usage']});
 const p=await browser.newPage({viewport:{width:1380,height:900}});
 p.setDefaultTimeout(30000);
 const issues=[];
 p.on('pageerror',e=>issues.push(e.name));
 p.on('response',r=>{if(r.status()>=500)issues.push(r.status()+' '+new URL(r.url()).pathname)});
 await p.route('**/*',r=>r.request().url().startsWith(host+'/')?r.continue():r.abort());
 const btn=name=>p.getByRole('button',{name,exact:true}).first();
 const tab=name=>p.locator('#tab-'+name).click();
 const dl=async(name,file)=>{
  const [d]=await Promise.all([p.waitForEvent('download'),btn(name).click()]);
  await d.saveAs('/out/'+file);
 };
 const open=async()=>{
  await p.getByText('History',{exact:true}).filter({visible:true}).first().click();
  await p.locator('button:visible').filter({hasText:'Fixture ligand'}).first().click();
  await p.locator('#tab-evidence:visible').waitFor();
 };
 try{
   await p.goto(host+'/');
   await btn('Build QSAR dataset').click();
   await open();await tab('evidence');
   const section=p.locator('#panel-evidence');
   await section.locator('.cohortBox').waitFor();
   await section.getByRole('checkbox').first().check();
   await section.getByRole('checkbox').nth(1).check();
   await dl('Export cohort + manifest','checked-cohort.xlsx');
   console.log('PASS dataset builder and cohort download');
   await tab('structures');
   const lab=p.locator('#panel-structures');
   const ref=lab.getByLabel('Reference structure');
   await ref.selectOption('0');
   await lab.locator('img.molPlate').evaluate(el=>el.decode());
   await lab.getByRole('button',{name:'3D',exact:true}).click();
   await lab.locator('.molCanvas').waitFor();
   await btn('Compare').click();
   assert.equal(await lab.locator('tbody tr').count(),2);
   await lab.locator('input[type=range]').press('End');
   assert.equal(await lab.locator('tbody tr').count(),1);
   await dl('Save comparison','comparison.json');
   await btn('Targets').click();await lab.getByText('Target evidence',{exact:true}).waitFor();
   await btn('ADMET screen').click();
   await lab.locator('.signals').waitFor();
   await btn('Literature').click();
   await lab.getByText(/Send the search term/).waitFor();
   console.log('PASS Structures 2D and 3D, Compare, threshold, JSON, Targets, ADMET and literature opt-in');
   await tab('pathways');await p.getByText(/No pathway mapping/).waitFor();
   await tab('network');
   const graph=p.locator('#panel-network');
   await graph.getByLabel('Focus a node').selectOption('COMPOUND:A');
   await graph.locator('.compoundLink').click();
   await p.getByRole('dialog',{name:'Compound details'}).locator('img').evaluate(el=>el.decode());
   await p.keyboard.press('Escape');
   await p.locator('dialog[open]').waitFor({state:'detached'});
   assert.equal(await graph.getByLabel('Focus a node').inputValue(),'COMPOUND:A');
   console.log('PASS network focus and exact molecular dialog, empty pathway state');
   await tab('overview');
   await p.locator('summary').filter({hasText:'Run details'}).first().click();
   await p.getByLabel('Private project',{exact:true}).fill('Notebook');
   await p.getByLabel('Private run notes').fill('Recorded separately');
   await btn('Save project and notes').click();
   await p.getByText('Saved to your history.').waitFor();
   await dl('Download run receipt · JSON','receipt.json');
   await p.reload();await open();
   await p.locator('summary').filter({hasText:'Run details'}).first().click();
   await p.waitForFunction(()=>Array.from(document.querySelectorAll('textarea')).some(e=>e.value==='Recorded separately'));
   console.log('PASS private run notes after refresh and receipt JSON');
   assert.deepEqual(issues,[]);
 }catch(e){
   console.log('FAIL',e.message.slice(0,440),issues);process.exitCode=1;
   await p.screenshot({path:'/out/problem-extra.png'}).catch(()=>{});
 }finally{await browser.close()}
})()