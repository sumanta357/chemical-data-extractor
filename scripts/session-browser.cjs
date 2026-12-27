// Disposable browser regression in the same network-none namespace as fixture-evidence.py.
const assert=require('node:assert/strict'), {chromium}=require('./core');
const host='http://127.0.0.1:10000';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.BROWSER_PATH||undefined,args:['--disable-dev-shm-usage']});
 const p=await browser.newPage({viewport:{width:1440,height:900}});
 p.setDefaultTimeout(18000);
 const issues=[];
 p.on('pageerror',e=>issues.push(e.name));
 const user={id:'fixture',aud:'authenticated',role:'authenticated',email:'fixture@example.invalid',app_metadata:{provider:'email'},user_metadata:{}};
 const token='fixture-bearer';
 let signed=0,out=0;
 await p.route('**/*',async route=>{
   const req=route.request(),u=new URL(req.url());
   if(u.origin===host){
     if(u.pathname==='/api/billing/config'){
       const res=await route.fetch();
       return route.fulfill({json:{...await res.json(),supabase:{url:'https://fixture.invalid',anon_key:'offline-only',providers:{email:true}}}});
     }
     if(u.pathname.startsWith('/api/')){
       const sess=req.headers().authorization==='Bearer '+token?'owner':'guest';
       const res=await route.fetch({headers:{...req.headers(),cookie:'fixture-session='+sess}});
       return route.fulfill({response:res});
     }
     return route.continue();
   }
   if(u.hostname==='fixture.invalid'){
     const headers={'Access-Control-Allow-Origin':host,'Access-Control-Allow-Headers':'*','Access-Control-Allow-Methods':'POST,GET,OPTIONS'};
     if(req.method()==='OPTIONS')return route.fulfill({status:204,headers});
     if(u.pathname.endsWith('/token')){signed++;return route.fulfill({headers,json:{user,token_type:'bearer',access_token:token,refresh_token:'offline',expires_in:3600}})}
     if(u.pathname.endsWith('/logout')){out++;return route.fulfill({headers,status:204})}
     if(u.pathname.endsWith('/user'))return route.fulfill({headers,json:user});
   }
   return route.abort();
 });
 const signIn=async()=>{
   await p.locator('button.signIn:visible').first().click();
   const form=p.locator('form:visible').filter({has:p.locator('input[type="password"]')}).first();
   await form.locator('input[type=email]').fill(user.email);
   await form.locator('input[type=password]').first().fill('offline-only-test');
   await form.locator('button[type=submit]').click();
   await p.getByText('Private shortlists',{exact:true}).waitFor({state:'attached'});
   await p.keyboard.press('Escape');
 };
 try{
   await p.goto(host+'/');await signIn();
   console.log('PASS sign-in with isolated provider');
   await p.getByText('History',{exact:true}).filter({visible:true}).first().click();
   await p.locator('button:visible').filter({hasText:'Fixture ligand'}).first().click();
   await p.locator('#tab-evidence:visible').click();
   const sec=p.locator('#panel-evidence');
   await sec.getByRole('checkbox').first().check();
   await sec.getByLabel('Project',{exact:true}).fill('Reopen');
   await sec.getByLabel('Shortlist notes').fill('Private note');
   await sec.getByRole('button',{name:'Save shortlist',exact:true}).click();
   await sec.getByText('Saved privately.').waitFor();
   await p.reload();
   const open=async()=>{
     await p.getByText('Private shortlists',{exact:true}).click();
     await p.getByRole('button',{name:/^Open Reopen/}).click();
     await p.getByText('Private note',{exact:true}).waitFor();
   };
   await open();console.log('PASS real UI save and reload');
   await p.getByRole('button',{name:/^Account ·/}).first().click();
   await p.getByRole('button',{name:'Sign out',exact:true}).click();
   await p.getByText('Private shortlists',{exact:true}).waitFor({state:'detached'});
   assert.equal(await p.getByText('Private note',{exact:true}).count(),0);
   await p.keyboard.press('Escape');
   await signIn();await open();assert.equal(signed,2);assert.equal(out,1);
   console.log('PASS UI sign out and sign back in, private selection retained');
   assert.deepEqual(issues,[]);
 }catch(e){
   console.log('FAIL',e.message.slice(0,356),signed,out,issues);
   console.log('visible buttons',await p.locator('button:visible').evaluateAll(els=>els.map(e=>e.innerText.slice(0,25)).slice(0,14)));
   process.exitCode=1;
 }finally{await browser.close()}
})()