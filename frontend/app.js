const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

const starterCode = `<!doctype html>
<html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;font-family:Inter,system-ui,sans-serif;background:#f8f8fb;color:#18191d}.app{min-height:100vh}.nav{height:68px;display:flex;align-items:center;justify-content:space-between;padding:0 5%;border-bottom:1px solid #e7e7ec;background:#fff}.logo{font-size:19px;font-weight:800}.logo span{color:#7154e9}.nav button{border:0;background:#18191d;color:white;padding:10px 16px;border-radius:8px}.content{padding:34px 5%}.hello{display:flex;justify-content:space-between;align-items:end;margin-bottom:27px}.hello h1{font-size:28px;margin:0 0 7px}.hello p{margin:0;color:#737680}.range{background:white;border:1px solid #e5e5eb;border-radius:8px;padding:8px 12px;color:#5c606a}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}.card{background:white;border:1px solid #e7e7ed;border-radius:13px;padding:18px;box-shadow:0 5px 20px #20203008}.metric small{color:#777b85}.metric h2{font-size:25px;margin:10px 0 5px}.up{color:#23a66d;font-size:12px}.grid{display:grid;grid-template-columns:2fr 1fr;gap:14px;margin-top:14px}.chart{height:255px}.chart-head{display:flex;justify-content:space-between}.chart-head h3{margin:0}.bars{height:170px;display:flex;gap:12px;align-items:end;padding:22px 5px 0;border-bottom:1px solid #eee}.bar{flex:1;background:linear-gradient(#8b6df3,#d8cefb);border-radius:5px 5px 0 0;position:relative}.bar:hover{filter:brightness(.93)}.bar:after{content:attr(data-v);position:absolute;top:-20px;width:100%;text-align:center;font-size:10px;color:#737680}.activity h3{margin-top:0}.event{display:flex;gap:10px;padding:12px 0;border-bottom:1px solid #eee}.dot{width:9px;height:9px;margin-top:5px;border-radius:50%;background:#785bea}.event p{margin:0;font-size:12px}.event small{color:#979aa2}@media(max-width:700px){.metrics{grid-template-columns:1fr 1fr}.grid{grid-template-columns:1fr}.nav span{display:none}}
</style></head><body><div class="app"><nav class="nav"><div class="logo"><span>▲</span> Arc Analytics</div><span>Dashboard &nbsp; Reports &nbsp; Customers</span><button>Invite team</button></nav><main class="content"><div class="hello"><div><h1>Good morning, Alex</h1><p>Here’s what’s happening with your business today.</p></div><div class="range">Last 30 days ▾</div></div><section class="metrics"><div class="card metric"><small>Total revenue</small><h2>$48,295</h2><span class="up">↑ 12.5% vs last month</span></div><div class="card metric"><small>Active users</small><h2>12,842</h2><span class="up">↑ 8.2% vs last month</span></div><div class="card metric"><small>Conversion rate</small><h2>4.62%</h2><span class="up">↑ 0.8% vs last month</span></div><div class="card metric"><small>Avg. order value</small><h2>$86.24</h2><span class="up">↑ 3.1% vs last month</span></div></section><section class="grid"><div class="card chart"><div class="chart-head"><h3>Revenue overview</h3><small>Revenue ●</small></div><div class="bars"><i class="bar" style="height:43%" data-v="$4k"></i><i class="bar" style="height:56%" data-v="$6k"></i><i class="bar" style="height:47%" data-v="$5k"></i><i class="bar" style="height:73%" data-v="$8k"></i><i class="bar" style="height:64%" data-v="$7k"></i><i class="bar" style="height:86%" data-v="$10k"></i><i class="bar" style="height:94%" data-v="$12k"></i></div></div><div class="card activity"><h3>Recent activity</h3><div class="event"><i class="dot"></i><p>New subscription<br><small>Olivia Martin · 2m ago</small></p></div><div class="event"><i class="dot" style="background:#42c69a"></i><p>Payment received<br><small>$249.00 · 18m ago</small></p></div><div class="event"><i class="dot" style="background:#f0b65f"></i><p>New team member<br><small>James joined · 1h ago</small></p></div></div></section></main></div></body></html>`;

let currentCode = starterCode;
let lastPrompt = '设计一个 SaaS 数据分析仪表盘，包含收入、用户趋势和转化漏斗';
let currentProjectId = null;
let signedInUser = null;
let generating = false;

function render(code = currentCode) { $('#previewFrame').srcdoc = code; $('#codeEditor').value = code; updateLines(); }
function updateLines(){ $('#lineCount').textContent = `${$('#codeEditor').value.split('\n').length} 行`; }
function toast(text){ const el=$('#toast'); el.textContent=text; el.classList.add('show'); clearTimeout(el.timer); el.timer=setTimeout(()=>el.classList.remove('show'),2200); }
function escapeHtml(text){ return text.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c])); }

async function api(path, options={}){
  const response=await fetch(path,{credentials:'same-origin',headers:{'Content-Type':'application/json',...(options.headers||{})},...options});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.detail||'请求失败，请稍后重试。');
  return data;
}
function projectTitleFromPrompt(prompt){
  if(/任务|看板|todo/i.test(prompt))return 'Task Flow';
  if(/咖啡|品牌|落地/i.test(prompt))return 'Brand Studio';
  if(/旅行|目的地/i.test(prompt))return 'Wander';
  return 'SaaS Analytics';
}
async function saveProject(){
  if(!signedInUser)return;
  const title=$('#projectTitle').textContent||projectTitleFromPrompt(lastPrompt);
  const body=JSON.stringify({title,prompt:lastPrompt,code:currentCode});
  $('#saveStatus').textContent='保存中…';
  try{
    const data=currentProjectId
      ?await api(`/api/projects/${currentProjectId}`,{method:'PUT',body})
      :await api('/api/projects',{method:'POST',body});
    currentProjectId=data.project.id; $('#saveStatus').textContent='✓ 已保存';
    await loadProjects(false);
  }catch(error){$('#saveStatus').textContent='保存失败';toast(error.message);}
}
async function loadProjects(openLatest=true){
  const {projects}=await api('/api/projects');
  const label=$('.project-label');
  $$('.project-item.saved-project').forEach(el=>el.remove());
  projects.slice(0,6).reverse().forEach(project=>{
    label.insertAdjacentHTML('afterend',`<button class="project-item saved-project" data-id="${project.id}"><span class="project-icon violet">◈</span><span><strong>${escapeHtml(project.title)}</strong><small>已持久保存</small></span><i>•••</i></button>`);
    const button=label.nextElementSibling;
    button.onclick=()=>openProject(project);
  });
  if(openLatest&&projects.length)openProject(projects[0]);
}
function openProject(project){
  currentProjectId=project.id; currentCode=project.code||starterCode; lastPrompt=project.prompt||'';
  $('#projectTitle').textContent=project.title; $('#promptInput').value=''; render(); showView('preview');
  $$('.project-item').forEach(x=>x.classList.toggle('active',Number(x.dataset.id)===project.id));
  $('#saveStatus').textContent='✓ 已保存';
}

function createApp(prompt){
  const p=prompt.toLowerCase();
  if(p.includes('任务')||p.includes('看板')||p.includes('todo')) return taskApp(prompt);
  if(p.includes('咖啡')||p.includes('品牌')||p.includes('落地')||p.includes('旅行')) return landingApp(prompt);
  return dashboardApp(prompt);
}
function dashboardApp(prompt){ return starterCode.replace('Good morning, Alex', prompt.includes('中文')?'早上好，Alex':'Good morning, Alex'); }
function taskApp(){ return `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>*{box-sizing:border-box}body{margin:0;background:#f3f5f8;color:#17202c;font-family:Inter,system-ui}.top{height:68px;padding:0 5%;display:flex;align-items:center;justify-content:space-between;background:#fff;border-bottom:1px solid #e3e7ec}.brand{font-size:20px;font-weight:800}.brand i{color:#6d52e5;font-style:normal}.top button,.add{border:0;border-radius:8px;background:#6d52e5;color:white;padding:10px 16px}.main{padding:32px 5%}.intro{display:flex;justify-content:space-between;align-items:end}.intro h1{margin:0 0 6px}.intro p{margin:0;color:#7a828e}.board{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:28px}.col{background:#e9edf2;border-radius:12px;padding:12px}.col-head{display:flex;justify-content:space-between;padding:4px 4px 12px;font-weight:700}.count{background:#d5dae2;border-radius:10px;padding:2px 8px;color:#66707e}.task{background:#fff;border:1px solid #dfe3e9;border-radius:10px;padding:15px;margin-bottom:10px;box-shadow:0 3px 12px #18202c0a}.task h3{font-size:14px;margin:0 0 9px}.task p{font-size:12px;color:#77808d;line-height:1.5}.tag{display:inline-block;font-size:10px;color:#674bd2;background:#eee9ff;padding:4px 7px;border-radius:5px}.person{float:right;width:24px;height:24px;background:#edd1bd;border-radius:50%;display:grid;place-items:center;font-size:8px}.add{width:100%;background:transparent;color:#757f8d;border:1px dashed #bdc5d0}@media(max-width:650px){.board{grid-template-columns:1fr}.top span{display:none}}</style></head><body><nav class="top"><div class="brand"><i>◆</i> Flowspace</div><span>Projects &nbsp; My tasks &nbsp; Calendar</span><button>+ New task</button></nav><main class="main"><div class="intro"><div><h1>Product launch</h1><p>Keep moving. You’re making great progress.</p></div><small>12 tasks · 68% complete</small></div><div class="board"><section class="col"><div class="col-head">待办 <span class="count">3</span></div><article class="task"><h3>优化移动端导航</h3><p>确保小屏幕上的主要操作清晰易用。</p><span class="tag">设计</span><i class="person">LM</i></article><article class="task"><h3>撰写发布公告</h3><p>整理核心功能和用户价值。</p><span class="tag">内容</span></article><button class="add">＋ 添加任务</button></section><section class="col"><div class="col-head">进行中 <span class="count">2</span></div><article class="task"><h3>构建分析仪表盘</h3><p>连接指标卡片与趋势图表。</p><span class="tag">开发</span><i class="person">JK</i></article><article class="task"><h3>用户体验测试</h3><p>邀请 5 位用户完成关键任务。</p><span class="tag">研究</span></article><button class="add">＋ 添加任务</button></section><section class="col"><div class="col-head">已完成 <span class="count">4</span></div><article class="task"><h3>建立视觉规范</h3><p>颜色、字体和间距系统已确定。</p><span class="tag">设计</span></article><article class="task"><h3>创建项目仓库</h3><p>基础工程和自动化流程已就绪。</p><span class="tag">开发</span></article><button class="add">＋ 添加任务</button></section></div></main></body></html>`; }
function landingApp(prompt){ const travel=prompt.includes('旅行'); return `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>*{box-sizing:border-box}body{margin:0;background:#f4efe7;color:#28231f;font-family:Georgia,serif}.nav{height:72px;display:flex;align-items:center;justify-content:space-between;padding:0 7%;position:absolute;width:100%;z-index:2;color:white}.nav strong{font-size:22px}.nav span{word-spacing:22px;font:13px system-ui}.nav button{border:1px solid #ffffff80;background:#ffffff15;color:white;padding:10px 17px;border-radius:22px}.hero{height:100vh;min-height:520px;padding:0 7%;display:flex;align-items:center;color:white;position:relative;overflow:hidden;background:linear-gradient(110deg,#1f2720cc,#16231c55),linear-gradient(135deg,#8e745a,#345447)}.hero:after{content:'';position:absolute;width:500px;height:500px;border:1px solid #ffffff40;border-radius:50%;right:-80px;top:80px;box-shadow:0 0 0 80px #ffffff09,0 0 0 160px #ffffff08}.copy{max-width:620px;position:relative;z-index:1}.over{font:11px system-ui;letter-spacing:.24em;text-transform:uppercase}.copy h1{font-size:clamp(46px,7vw,92px);font-weight:400;line-height:.95;margin:22px 0}.copy p{font:16px/1.7 system-ui;max-width:480px;color:#ffffffc4}.cta{margin-top:28px;border:0;border-radius:30px;background:#e9d6b5;color:#28231f;padding:14px 22px;font-weight:700}.note{position:absolute;bottom:30px;right:7%;z-index:2;font:12px system-ui;color:#ffffffb5;text-align:right}@media(max-width:600px){.nav span{display:none}.hero:after{right:-330px}.note{display:none}}</style></head><body><nav class="nav"><strong>${travel?'Wander':'NOMA'}</strong><span>${travel?'目的地 灵感 故事':'SHOP STORY JOURNAL'}</span><button>探索系列</button></nav><main class="hero"><div class="copy"><div class="over">${travel?'为好奇心而生':'Small batch · thoughtfully made'}</div><h1>${travel?'去更远的地方，遇见更大的世界。':'Slow mornings. Better coffee.'}</h1><p>${travel?'从山川湖海到城市巷陌，为你精选值得停留的目的地与独特体验。':'精选产地豆，小批量烘焙。每一杯，都为日常留出一点从容。'}</p><button class="cta" onclick="this.textContent='已加入探索清单 ✓'">${travel?'开始探索 →':'选购咖啡 →'}</button></div><div class="note">${travel?'本期精选 · 大理':'ETHIOPIA · GUJI'}<br>${travel?'苍山脚下的慢生活':'Floral · Peach · Honey'}</div></main></body></html>`; }

async function generate(prompt){
  if(!prompt.trim()||generating)return; generating=true; lastPrompt=prompt.trim(); $('#sendPrompt').disabled=true;
  $('#messages').insertAdjacentHTML('beforeend',`<div class="message user-message"><div class="bubble">${escapeHtml(lastPrompt)}</div></div><div class="message agent-message process"><div class="agent-avatar">✣</div><div class="bubble"><p class="message-label">ATOMS AGENT</p><p>理解需求，正在构建应用…</p><div class="step-card"><div class="step running"><span class="check">•</span><span>分析需求与页面结构</span></div><div class="step"><span class="check">·</span><span>创建视觉系统与组件</span></div><div class="step"><span class="check">·</span><span>编写交互并渲染预览</span></div></div></div></div>`);
  const msg=$('.messages'); msg.scrollTop=msg.scrollHeight; const steps=$$('.process .step'); $('#generationStatus strong').textContent='Agent 正在生成'; $('#generationStatus small').textContent='分析你的需求并编写应用代码';
  for(let i=0;i<steps.length;i++){ await new Promise(r=>setTimeout(r,650)); steps[i].classList.remove('running'); steps[i].querySelector('.check').textContent='✓'; if(steps[i+1])steps[i+1].classList.add('running'); }
  currentCode=createApp(lastPrompt); $('#projectTitle').textContent=projectTitleFromPrompt(lastPrompt); render(); await saveProject(); $('.process').classList.remove('process'); $('#messages').insertAdjacentHTML('beforeend',`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble"><p>应用已生成并安全保存。你可以切换到 <strong>Code</strong> 修改任意细节，或继续告诉我想调整什么。</p></div></div>`); msg.scrollTop=msg.scrollHeight;
  $('#generationStatus strong').textContent='应用已生成'; $('#generationStatus small').textContent='代码与预览已同步'; $('#sendPrompt').disabled=false; generating=false; $('#promptInput').value=''; showView('preview');
}
function showView(name){ $$('.view-tab').forEach(b=>b.classList.toggle('active',b.dataset.view===name)); $('#previewStage').classList.toggle('hidden',name!=='preview'); $('#codeStage').classList.toggle('hidden',name!=='code'); if(name==='code'){$('#codeEditor').focus();updateLines();} }

render();
$('#sendPrompt').onclick=()=>generate($('#promptInput').value);
$('#promptInput').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();generate(e.target.value)}});
$$('.suggestion').forEach(b=>b.onclick=()=>{ $('#promptInput').value=b.dataset.prompt; generate(b.dataset.prompt); });
$$('.view-tab').forEach(b=>b.onclick=()=>showView(b.dataset.view));
$$('.device').forEach(b=>b.onclick=()=>{$$('.device').forEach(x=>x.classList.remove('active'));b.classList.add('active');$('#browserFrame').style.width=b.dataset.width;});
$('#refreshPreview').onclick=()=>{render();toast('预览已刷新')};
$('#applyCode').onclick=async()=>{currentCode=$('#codeEditor').value;render();showView('preview');await saveProject();toast('代码已应用并保存')};
$('#codeEditor').addEventListener('input',()=>{$('#saveStatus').textContent='未应用更改';updateLines()});
$('#openPreview').onclick=()=>{const blob=new Blob([currentCode],{type:'text/html'});window.open(URL.createObjectURL(blob),'_blank')};
$('#regenerate').onclick=()=>generate(lastPrompt);
$('#clearChat').onclick=()=>location.reload();
$('#newProject').onclick=()=>{currentProjectId=null;currentCode=starterCode;lastPrompt='';$('#projectTitle').textContent='Untitled App';$('#promptInput').value='';render();$('#promptInput').focus();toast('描述一个新应用，开始创建')};
$$('.project-item').forEach(b=>b.onclick=()=>{currentProjectId=null;$$('.project-item').forEach(x=>x.classList.remove('active'));b.classList.add('active');$('#promptInput').value=b.dataset.prompt;$('#projectTitle').textContent=b.querySelector('strong').textContent;toast('项目需求已载入')});
$('#shareButton').onclick=()=>{navigator.clipboard?.writeText(location.href);toast('项目链接已复制')};
$('#deployButton').onclick=()=>toast('Demo 已可在本地分享预览');

let authStep='email';
let resendTimer=null;
function startCountdown(seconds=60){
  clearInterval(resendTimer); const button=$('#resendCode'); button.disabled=true;
  const update=()=>{if(seconds<=0){clearInterval(resendTimer);button.disabled=false;$('#countdown').textContent='';return;}$('#countdown').textContent=`(${seconds}s)`;seconds-=1;};
  update();resendTimer=setInterval(update,1000);
}
function resetEmailAuth(){
  authStep='email';$('#authEmail').disabled=false;$('#authCode').value='';$('#codeRow').classList.add('hidden');
  $('#devCode').classList.add('hidden');$('#devCode').textContent='';$('#authError').textContent='';
  $('#authSubmit').textContent='获取邮箱验证码';clearInterval(resendTimer);
}
async function requestCode(){
  const email=$('#authEmail').value.trim();
  const data=await api('/api/auth/email-code',{method:'POST',body:JSON.stringify({email})});
  authStep='code';$('#authEmail').disabled=true;$('#codeRow').classList.remove('hidden');
  $('#authSubmit').textContent='验证并继续';$('#authCode').focus();startCountdown();
  if(data.dev_code){$('#devCode').classList.remove('hidden');$('#devCode').innerHTML=`本地开发验证码：<strong>${data.dev_code}</strong><br>配置 SMTP 后验证码将只发送到邮箱。`;}
  toast(data.message);
}
function showSignedIn(user){
  signedInUser=user; $('#authOverlay').classList.add('hidden'); $('#profileName').textContent=user.name;
  $('#profileEmail').textContent=user.email; $('#profileAvatar').textContent=user.name.slice(0,2).toUpperCase(); $('#accountIdentity').textContent=user.email;
}
$('#authForm').onsubmit=async event=>{
  event.preventDefault(); $('#authError').textContent=''; $('#authSubmit').disabled=true;
  try{
    if(authStep==='email'){await requestCode();}
    else{const data=await api('/api/auth/email-code/verify',{method:'POST',body:JSON.stringify({email:$('#authEmail').value.trim(),code:$('#authCode').value.trim()})});showSignedIn(data.user);await loadProjects();toast(data.is_new_user?'邮箱验证成功，账户已自动创建':'验证成功，欢迎回来');}}
  catch(error){$('#authError').textContent=error.message;}finally{$('#authSubmit').disabled=false;}
};
$('#resendCode').onclick=async()=>{try{$('#authError').textContent='';await requestCode();}catch(error){$('#authError').textContent=error.message;}};
$('#profileButton').onclick=()=>$('#accountMenu').classList.toggle('show');
$('#logoutButton').onclick=async()=>{await api('/api/auth/logout',{method:'POST'});signedInUser=null;currentProjectId=null;$('#accountMenu').classList.remove('show');$('#authOverlay').classList.remove('hidden');resetEmailAuth();toast('已安全退出')};
(async function restoreSession(){
  try{const {user}=await api('/api/auth/me');showSignedIn(user);await loadProjects();}
  catch{$('#authOverlay').classList.remove('hidden');}
})();
