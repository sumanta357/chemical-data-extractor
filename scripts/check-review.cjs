// Offline component checks with fixture hooks. No DOM, browser or external account.
const ts = require('typescript');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const path = require('node:path');

function fixture(file, extra = '') {
  const source = fs.readFileSync(path.join(__dirname, '..', file), 'utf8') + extra;
  const code = ts.transpileModule(source, {compilerOptions:{
    jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
  }}).outputText;
  const slots = [];
  let index, first = true;
  const hooks = {
    useState(initial) {
      const i = index++;
      if (first) slots[i] = initial;
      return [slots[i], v => slots[i] = typeof v === 'function' ? v(slots[i]) : v];
    },
    useRef: current => ({current}),
    useMemo: fn => fn(),
    useEffect: fn => { if (first) fn(); },
  };
  const api = {authHeaders:async()=>({}), cx:()=>'', gradeTone:()=>'', getSupabase:()=>({auth}), note:()=>''};
  const mod = {};
  const jsx = (type,props) => ({type,props});
  new Function('exports','require',code)(mod, name =>
    name === 'react' ? hooks : name === 'react/jsx-runtime' ? {jsx,jsxs:jsx} : api);
  return props => {
    index = 0;
    const result = (mod.CompoundTable || mod.default)(props);
    first = false;
    const nodes = [];
    function visit(el) {
      if (Array.isArray(el)) return el.forEach(visit);
      if (!el?.props) return;
      nodes.push(el);
      visit(el.props.children);
    }
    visit(result);
    return type => nodes.filter(n=>n.type===type).map(n=>n.props);
  };
}

let auth;
async function reset(event, code) {
  let listener, updates=0, exits=0;
  global.window = {location:{search:code,pathname:'/reset-password/'},history:{replaceState(){}}};
  auth = {
    onAuthStateChange(fn){listener=fn;return {data:{subscription:{unsubscribe(){}}}};},
    async exchangeCodeForSession(){
      if (!event) throw new Error('Expired');
      listener(event);
      return {data:{session:{}}};
    },
    async updateUser(){updates++;return {};},
    async signOut(){exits++;return {};},
  };
  const render = fixture('app/reset-password/page.tsx');
  render();
  await new Promise(resolve=>setImmediate(resolve));
  const forms = render()('form');
  if (event !== 'PASSWORD_RECOVERY' || !code) return assert.equal(forms.length,0);
  await forms[0].onSubmit({preventDefault(){}});
  assert.equal(updates,1);
  assert.equal(exits,1);
  assert.equal(render()('form').length,0);
}

async function table(kind) {
  const render = fixture('components/ResultsView.tsx','\nexport {CompoundTable};');
  const compounds = Array.from({length:102},(_,i)=>({
    name:'C'+String(i).padStart(3,'0'),uid:'id'+i,grade:null,datapoints:4,targets:[],potency_score:7,
    molecular_weight:i?String(i):'',evidence_count:2,target_count:1,
  }));
  const intel = {search_id:kind,filter:{target:'T',min_pchembl:5},feasibility:{compounds}};
  let request;
  global.fetch = async (url,options)=>{request=JSON.parse(options.body);return {ok:false};};
  const view = ()=>render({intel,loading:false});
  for (const descending of [false,true]) {
    const buttons = view()('button');
    assert.equal(view()('tbody')[0].children.length,100);
    await buttons[0].onClick();
    const expected = compounds.map(c=>c.uid);
    assert.deepEqual(request,{...intel.filter,order:descending?expected.reverse():expected});
    buttons[1].onClick();
  }
  view()('input')[0].onChange({target:{checked:true}});
  view()('button')[7].onClick();
  await view()('button')[0].onClick();
  assert.equal(request.order.at(-1),'id0');
  assert.equal(request.order[0],'id101');
}

async function forgot() {
  const source = fs.readFileSync(path.join(__dirname, '..', 'components/AccountPanel.tsx'), 'utf8');
  const code = ts.transpile(source.slice(source.indexOf('async function submitForgot('),
    source.indexOf('async function saveProfile(')), {target:ts.ScriptTarget.ES2022});
  const notices=[], redirects=[];
  const fake={auth:{async resetPasswordForEmail(email,options){
    redirects.push(options.redirectTo);
    if (notices.length) throw new Error('throttled');
    return {};
  }}};
  global.window={location:{origin:'https://fixture.invalid'}};
  const submit = new Function('supabase','email','setNotice','setBusy','setError',
    code+';return submitForgot;')(fake,'dummy@example.invalid',v=>notices.push(v),()=>{},err=>assert.equal(err,null));
  await submit({preventDefault(){}});
  await submit({preventDefault(){}});
  assert.deepEqual(redirects,Array(2).fill('https://fixture.invalid/reset-password/'));
  assert.equal(notices.length,2);
  assert.equal(notices[0],notices[1]);
}

(async()=>{
  await forgot();
  for (const kind of ['ligand','protein']) await table(kind);
  for (const event of [null,'SIGNED_IN','PASSWORD_RECOVERY']) await reset(event,'?code=fixture');
  await reset('PASSWORD_RECOVERY','');
  console.log('PASS neutral repeat reset, two 102-row views, sorting, missing last, recovery event, expired/invalid link, sign out');
})().catch(e=>{console.error(e.message);process.exitCode=1;});
