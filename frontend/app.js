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
let currentAnalysis = '';
let currentPrd = '';
let generationMode = 'local-fallback';
let awaitingConfirmation = false;
let previewObjectUrl = null;
let requirementRound = 0;
let requirementHistory = [];
let requirementState = {};
let requirementStatus = 'clarifying';
let currentPreviewUrl = '';
let workspaceMode = false;
let buildPollTimer = null;
let pendingModification = '';

function render(code = currentCode) {
  if(currentPreviewUrl){const frame=$('#previewFrame');frame.src=`${currentPreviewUrl}?v=${Date.now()}`;return;}
  const frame=$('#previewFrame');const previous=previewObjectUrl;previewObjectUrl=URL.createObjectURL(new Blob([code],{type:'text/html;charset=utf-8'}));
  frame.removeAttribute('srcdoc');frame.src=previewObjectUrl;frame.onload=()=>{if(previous)URL.revokeObjectURL(previous);};
  $('#codeEditor').value=code;updateLines();
}
function updateLines(){ $('#lineCount').textContent = `${$('#codeEditor').value.split('\n').length} 行`; }
function toast(text){ const el=$('#toast'); el.textContent=text; el.classList.add('show'); clearTimeout(el.timer); el.timer=setTimeout(()=>el.classList.remove('show'),2200); }
function escapeHtml(text){ return text.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c])); }

function cleanRequirementText(text){
  return text.replace(/```[a-z]*|```/gi,'').replace(/^\s{0,3}#{1,6}\s*/gm,'').replace(/^\s*[-*+]\s+/gm,'').replace(/^\s*\d+[.)、]\s*/gm,'').replace(/\*\*|__/g,'').trim();
}
function requirementVisual(text,label){
  const headings=new Set(['产品定义','已确认依据','V0.1范围','AI建议与假设','技术范围判断','技术方案','数据与接口','权限与安全','剩余待确认','需求背景','产品目标','非目标','目标用户','用户痛点','核心场景','用户故事','功能需求','非功能需求','业务规则','信息架构与前端交互','后端服务与接口','数据模型与持久化','角色权限与安全','正常流程','异常流程','异常与边界','边界条件','验收标准','优先级','风险与依赖','数据指标','待确认问题','本轮变化','质量评审','产品或功能名称','用户问题','业务目标','已知限制','用户明确表达','已确认事实','V0.1候选模块','AI建议','AI假设','待确认','信息冲突','本轮关键问题','需求就绪度']);
  const lines=cleanRequirementText(text).split(/\r?\n/).map(x=>x.trim()).filter(Boolean);let groups=[];let current={title:label,items:[]};
  lines.forEach(line=>{const normalized=line.replace(/[：:]$/,'');if(headings.has(normalized)){if(current.items.length)groups.push(current);current={title:normalized,items:[]};}else{current.items.push(line.replace(/^[•·]\s*/,''));}});if(current.items.length)groups.push(current);
  return `<div class="requirement-journey">${groups.map((group,index)=>`<section class="requirement-card"><div class="requirement-index">${String(index+1).padStart(2,'0')}</div><div><h4>${escapeHtml(group.title)}</h4>${group.items.map(item=>`<p><span></span>${escapeHtml(item)}</p>`).join('')}</div></section>`).join('')}</div>`;
}

function listItems(items,empty='暂无'){
  const values=Array.isArray(items)&&items.length?items:[empty];
  return `<div class="fact-list">${values.map(item=>`<p><span></span>${escapeHtml(String(item))}</p>`).join('')}</div>`;
}
function factExtractionVisual(extraction){
  const facts=Array.isArray(extraction.validated_facts)?extraction.validated_facts:(Array.isArray(extraction.explicit_facts)?extraction.explicit_facts:[]);
  const signals=Array.isArray(extraction.signals)?extraction.signals:[];
  const claims=Array.isArray(extraction.semantic_claims)?extraction.semantic_claims:[];
  const unmapped=Array.isArray(extraction.unmapped_facts)?extraction.unmapped_facts:[];
  const assumptions=Array.isArray(extraction.candidate_assumptions)?extraction.candidate_assumptions:[];
  const relations=Array.isArray(extraction.relations)?extraction.relations:[];
  const ambiguities=Array.isArray(extraction.ambiguities)?extraction.ambiguities:[];
  const corrections=Array.isArray(extraction.corrections)?extraction.corrections:[];
  const references=Array.isArray(extraction.resolved_references)?extraction.resolved_references:[];
  const unresolvedReferences=Array.isArray(extraction.unresolved_references)?extraction.unresolved_references:[];
  const missing=Array.isArray(extraction.missing_fields)?extraction.missing_fields:[];
  const trace=Array.isArray(extraction.analysis_trace)?extraction.analysis_trace:[];
  const validation=extraction.validation||{};
  return `<div class="parser-result">
    <div class="parser-validation"><div><strong>程序校验${validation.passed?'通过':'失败'}</strong><small>${escapeHtml(validation.validator||'deterministic-v1')} · ${Number(validation.claim_count||claims.length)} 个 Claims · ${Number(validation.fact_count||0)} 条映射事实</small></div><b class="${validation.passed?'passed':'failed'}">${validation.passed?'VALIDATED':'REJECTED'}</b></div>
    <section class="parser-section"><header><strong>Requirement Signals</strong><b>${signals.length}</b></header><div class="signal-cloud">${signals.length?signals.map(x=>`<span>${escapeHtml(x.type||'UNKNOWN')}</span>`).join(''):'<p class="parser-empty">未识别到需求信号</p>'}</div></section>
    <section class="parser-section"><header><strong>Atomic Semantic Claims</strong><b>${claims.length}</b></header><div class="parser-facts">${claims.length?claims.map(x=>`<article><em>${escapeHtml(x.signal_type||'UNKNOWN')}</em><h4>${escapeHtml(x.claim)}</h4><p>原文证据：${escapeHtml(x.evidence)}</p><small>${escapeHtml(x.status||'explicit')} · 置信度 ${Math.round(Number(x.confidence||0)*100)}%</small></article>`).join(''):'<p class="parser-empty">没有形成有效 Claim</p>'}</div></section>
    <section class="parser-section"><header><strong>原子事实与原文证据</strong><b>${facts.length}</b></header><div class="parser-facts">${facts.length?facts.map(x=>`<article><em>${escapeHtml(x.field)}</em><h4>${escapeHtml(x.value)}</h4><p>原文证据：${escapeHtml(x.evidence)}</p><small>${escapeHtml(x.status||'explicit')} · 置信度 ${Math.round(Number(x.confidence||0)*100)}% · [${Number(x.evidence_start||0)}, ${Number(x.evidence_end||0)})</small></article>`).join(''):'<p class="parser-empty">本轮没有提取到可验证事实</p>'}</div></section>
    ${unmapped.length?`<section class="parser-section unmapped"><header><div><strong>Unmapped Facts</strong><small>信息被完整保留，没有强塞进错误字段</small></div><b>${unmapped.length}</b></header><div class="parser-facts">${unmapped.map(x=>`<article><em>${escapeHtml(x.signal_type||'UNKNOWN')}</em><h4>${escapeHtml(x.claim)}</h4><p>原文证据：${escapeHtml(x.evidence||'')}</p></article>`).join('')}</div></section>`:''}
    ${assumptions.length?`<section class="parser-section candidate-assumptions"><header><div><strong>Candidate Assumptions</strong><small>推断不会进入 confirmedFacts</small></div><b>${assumptions.length}</b></header>${listItems(assumptions.map(x=>x.claim),'暂无候选假设')}</section>`:''}
    ${relations.length?`<section class="parser-section relations"><header><strong>Lightweight Relations</strong><b>${relations.length}</b></header>${listItems(relations.map(x=>`${x.subject} → ${x.relation} → ${x.object}`))}</section>`:''}
    ${references.length?`<section class="parser-section reference-resolution"><header><div><strong>外部产品引用消歧</strong><small>只确认名称指代，不自动补充为用户需求</small></div><b>${references.length}</b></header><div class="parser-facts">${references.map(x=>`<article><em>VERIFIED REFERENCE</em><h4>${escapeHtml(x.canonical_name||x.mention)}</h4><p>${escapeHtml(x.category||'')}</p><small>${escapeHtml(x.summary||'')}</small><p><a href="${escapeHtml(x.source_url||'#')}" target="_blank" rel="noopener noreferrer">${escapeHtml(x.source_label||'查看可信来源')}</a></p></article>`).join('')}</div></section>`:''}
    ${unresolvedReferences.length?`<section class="parser-section unresolved-reference"><header><div><strong>引用尚未核验</strong><small>搜索失败时不会猜测产品含义</small></div><b>${unresolvedReferences.length}</b></header>${unresolvedReferences.map(x=>`<p><strong>${escapeHtml(x.mention||'未知引用')}</strong><small>${escapeHtml(x.reason||'缺少官方来源')}</small></p>`).join('')}</section>`:''}
    <section class="parser-section parser-trace"><header><div><strong>可验证的解析轨迹</strong><small>展示证据与判断结果，不包含模型内部隐藏推理</small></div><b>${trace.length}</b></header><div class="trace-list">${trace.map((step,index)=>`<article><i>${String(index+1).padStart(2,'0')}</i><div><em>${escapeHtml(step.stage)}</em><h4>${escapeHtml(step.title)}</h4><p>${escapeHtml(step.description)}</p>${Array.isArray(step.evidence)&&step.evidence.length?`<small>依据：${step.evidence.map(escapeHtml).join('；')}</small>`:''}</div></article>`).join('')}</div></section>
    <div class="parser-grid"><section class="parser-section ambiguity"><header><strong>不完整或有歧义</strong><b>${ambiguities.length}</b></header>${ambiguities.length?ambiguities.map(x=>`<p><span>${escapeHtml(x.expression)}</span>${escapeHtml(x.reason)}</p>`).join(''):'<p class="parser-empty">未发现明确歧义表达</p>'}</section><section class="parser-section missing"><header><strong>尚未提供的字段</strong><b>${missing.length}</b></header>${listItems(missing,'当前关键字段已提供')}</section></div>
    ${corrections.length?`<section class="parser-section corrections"><header><strong>检测到用户修正</strong><b>${corrections.length}</b></header>${corrections.map(x=>`<p><del>${escapeHtml(x.previous_value)}</del><span>→</span><ins>${escapeHtml(x.new_value)}</ins><small>${escapeHtml(x.evidence)}</small></p>`).join('')}</section>`:''}
  </div>`;
}
function requirementStateVisual(state){
  const score=Number(state.readiness_score||0);
  const gate=state.build_readiness||{};
  const ready=gate.ready===true;
  const nonBlocking=Array.isArray(gate.nonBlockingMissingFields)?gate.nonBlockingMissingFields:[];
  const conflicts=Array.isArray(state.conflicts)?state.conflicts:[];
  const changes=Array.isArray(state.changes)?state.changes:[];
  const questions=Array.isArray(state.questions)?state.questions.slice(0,3):[];
  const modules=Array.isArray(state.candidate_modules)?state.candidate_modules:[];
  const suggestions=Array.isArray(state.ai_suggestions)?state.ai_suggestions:[];
  return `<div class="state-overview">
    <div class="readiness"><div><span>Prototype 构建就绪度</span><strong>${score}%</strong></div><div class="readiness-track"><i style="width:${Math.max(0,Math.min(100,score))}%"></i></div><small>${escapeHtml(gate.reason||(questions.length?'仍有会改变产品方向的阻塞问题':'当前信息足以构建第一版'))}</small>${ready&&nonBlocking.length?`<small>允许暂缺：${nonBlocking.map(escapeHtml).join('、')}</small>`:''}</div>
    <div class="state-grid">
      <section class="state-card"><em>产品</em><h4>${escapeHtml(state.product_name||'待命名产品')}</h4><p>${escapeHtml(state.user_problem||'用户问题待确认')}</p></section>
      <section class="state-card"><em>业务目标</em><h4>${escapeHtml(state.business_goal||'待确认')}</h4>${listItems(state.target_users,'目标用户待确认')}</section>
    </div>
    <section class="module-panel"><header><div><strong>V0.1 候选产品模块</strong><small>这是用于讨论和取舍的产品草案，不是技术模板</small></div><b>${modules.length} 个候选</b></header><div class="module-grid">${modules.map((x,i)=>`<article class="module-card ${x.source==='用户明确'?'user-sourced':'ai-sourced'}"><div><i>${String(i+1).padStart(2,'0')}</i><em>${escapeHtml(x.source||'AI建议')}</em></div><h4>${escapeHtml(x.name)}</h4><p>${escapeHtml(x.description||'')}</p><small>${escapeHtml(x.priority||'V0.1候选')}</small></article>`).join('')}</div></section>
    <div class="state-grid evidence-grid">
      <section class="state-card confirmed"><em>多轮已确认</em>${listItems(state.confirmed_facts,'首轮暂无多轮确认结论')}</section>
      <section class="state-card suggestion"><em>AI 建议</em>${suggestions.length?listItems(suggestions.map(x=>`${x.suggestion}｜${x.rationale}`)):listItems([], '本轮未新增产品建议')}</section>
      <section class="state-card assumption"><em>AI 假设</em>${listItems(state.assumptions,'本轮未采用临时假设')}</section>
    </div>
    ${conflicts.length?`<section class="conflict-panel"><strong>发现信息冲突</strong>${conflicts.map(x=>`<p>${escapeHtml(x.description)}<small>影响：${escapeHtml(x.impact)}</small></p>`).join('')}</section>`:''}
    ${changes.length?`<section class="change-panel"><strong>本轮发生的变化</strong>${changes.map(x=>`<p>${escapeHtml(x.change)}<small>原因：${escapeHtml(x.reason)}</small></p>`).join('')}</section>`:''}
    ${questions.length?`<section class="question-panel"><header><span>Grilling Frontier · 只询问前置决策已确定的问题</span><b>${questions.length} 项待确认</b></header>${questions.map((x,i)=>`<article><i>${escapeHtml(x.id||`Q${i+1}`)}</i><div><em>❓ ${escapeHtml(x.title||x.category)}</em><h4>${escapeHtml(x.question)}</h4><p>${escapeHtml(x.why_it_matters)}</p>${x.recommendation?`<p class="question-recommendation">➡️ ${escapeHtml(x.recommendation)}</p>`:''}${Array.isArray(x.options)&&x.options.length?`<div class="question-options">${x.options.map(option=>`<button class="question-option" data-question="${escapeHtml(x.id||`Q${i+1}`)}" data-prefix="${escapeHtml(x.answer_prefix||'')}" data-value="${escapeHtml(option)}">${escapeHtml(option)}</button>`).join('')}</div>`:''}</div></article>`).join('')}</section>`:''}
  </div>`;
}

function productBriefVisual(brief){
  const sections=[
    ['01','产品定义','productDefinition'],
    ['02','目标用户与核心问题','targetUsersAndCoreProblem'],
    ['03','V0.1 核心能力','coreCapabilities'],
    ['04','核心用户流程','coreUserFlow'],
    ['05','V0.1 明确不做','nonGoals'],
    ['06','未确认但不阻塞 Build 的事项','nonBlockingOpenItems']
  ];
  const badge=item=>`<em class="brief-source ${String(item.source||'').toLowerCase().replace(/\s+/g,'-')}">${escapeHtml(item.source||'AI Assumption')}</em>`;
  return `<div class="product-brief">${sections.map(([number,title,key])=>{const items=Array.isArray(brief?.[key])?brief[key]:[];const flow=key==='coreUserFlow';return `<section class="brief-section ${flow?'brief-flow':''}"><header><i>${number}</i><strong>${title}</strong></header><div>${items.length?items.map((item,index)=>`<article>${flow?`<b>${index+1}</b>`:'<span></span>'}<p>${escapeHtml(item.text)}</p>${badge(item)}</article>`).join(flow?'<div class="brief-arrow">→</div>':''):'<p class="brief-empty">当前没有需要补充的内容</p>'}</div></section>`;}).join('')}</div>`;
}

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
  if(/数据|分析|saas|仪表盘/i.test(prompt))return 'SaaS Analytics';
  return (prompt||'Untitled App').replace(/\s+/g,' ').slice(0,22);
}
async function saveProject(){
  if(!signedInUser)return;
  const title=$('#projectTitle').textContent||projectTitleFromPrompt(lastPrompt);
  const body=JSON.stringify({title,prompt:lastPrompt,code:currentCode,analysis:currentAnalysis,prd:currentPrd,generation_mode:generationMode,requirement_history:JSON.stringify(requirementHistory),requirement_state:JSON.stringify(requirementState),requirement_status:requirementStatus,requirement_round:requirementRound});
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
  projects.slice().reverse().forEach(project=>{
    label.insertAdjacentHTML('afterend',`<button class="project-item saved-project" data-id="${project.id}"><span class="project-icon violet">◈</span><span><strong>${escapeHtml(project.title)}</strong><small>已持久保存</small></span><i>•••</i></button>`);
    const button=label.nextElementSibling;
    button.onclick=()=>openProject(project);
  });
  if(openLatest&&projects.length)openProject(projects[0]);
}
function renderConversationHistory(){
  const messages=$('#messages');
  if(!messages)return;
  const entries=Array.isArray(requirementHistory)?requirementHistory:[];
  if(!entries.length){
    messages.innerHTML=`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble"><p class="message-label">HISTORY</p><p>这个项目还没有已保存的需求对话。</p></div></div>`;
    return;
  }
  messages.innerHTML=entries.map((entry,index)=>{
    const role=entry?.role==='user'?'user':'assistant';
    const content=String(entry?.content||'').trim();
    if(role==='user')return `<div class="message user-message"><div class="bubble">${escapeHtml(content)}</div></div>`;
    const isAnalysis=content===currentAnalysis&&content.length>80;
    return `<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble ${isAnalysis?'wide-bubble':''}"><p class="message-label">${isAnalysis?'SAVED REQUIREMENT ANALYSIS':`AGENT · ${index+1}`}</p>${isAnalysis?requirementVisual(content,'历史需求分析'):`<p>${escapeHtml(content)}</p>`}</div></div>`;
  }).join('');
  if(requirementState?.product_brief&&Object.keys(requirementState.product_brief).length){
    messages.insertAdjacentHTML('beforeend',`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble wide-bubble"><p class="message-label">SAVED PRODUCT BRIEF</p>${productBriefVisual(requirementState.product_brief)}</div></div>`);
  }
  messages.scrollTop=messages.scrollHeight;
}
function startNewConversation(){
  clearTimeout(buildPollTimer);buildPollTimer=null;
  generating=false;pendingModification='';currentProjectId=null;currentCode=starterCode;
  currentPreviewUrl='';workspaceMode=false;lastPrompt='';currentAnalysis='';currentPrd='';
  generationMode='local-fallback';awaitingConfirmation=false;requirementRound=0;
  requirementHistory=[];requirementState={};requirementStatus='clarifying';
  $('#sendPrompt').disabled=false;$('#codeEditor').readOnly=false;$('#applyCode').disabled=false;
  $('#projectTitle').textContent='Untitled App';$('#promptInput').value='';
  $('#promptInput').placeholder='描述你的新需求，我们会先确认需求再开始构建…';
  $('#messages').innerHTML=`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble"><p class="message-label">NEW CONVERSATION</p><h2>这是一个全新的需求对话</h2><p>描述你希望解决的问题、目标用户或使用场景。我会先提取事实并与你确认需求，不会修改刚才的历史项目。</p></div></div>`;
  $('#fileTree').innerHTML='<strong>WORKSPACE</strong><p>需求确认并构建后显示真实文件</p>';
  $('#activeFile').textContent='index.html';$('#activeFileType').textContent='新项目';
  $('#generationStatus strong').textContent='等待新需求';$('#generationStatus small').textContent='新会话尚未保存，发送第一条消息后自动创建项目';
  $('#saveStatus').textContent='尚未保存';
  $$('.project-item').forEach(item=>item.classList.remove('active'));
  render();showView('preview');$('#promptInput').focus();
  toast('已创建全新对话');
}
function openProject(project){
  currentProjectId=project.id; currentCode=project.code||starterCode; lastPrompt=project.prompt||'';
  awaitingConfirmation=project.requirement_status==='document_ready';requirementRound=Number(project.requirement_round||0);
  try{requirementHistory=JSON.parse(project.requirement_history||'[]');}catch{requirementHistory=[];}
  try{requirementState=JSON.parse(project.requirement_state||'{}');}catch{requirementState={};}
  requirementStatus=project.requirement_status||'clarifying';
  currentPreviewUrl=project.preview_url||'';workspaceMode=Boolean(currentPreviewUrl);$('#codeEditor').readOnly=workspaceMode;$('#applyCode').disabled=workspaceMode;
  currentAnalysis=project.analysis||'';currentPrd=project.prd||'';generationMode=project.generation_mode||'local-fallback';
  $('#projectTitle').textContent=project.title; $('#promptInput').value=''; renderConversationHistory();render(); showView('preview');
  $$('.project-item').forEach(x=>x.classList.toggle('active',Number(x.dataset.id)===project.id));
  $('#saveStatus').textContent='✓ 已保存';
  if(project.build_state&&project.build_state!=='DISCOVERY')restoreAgenticBuild(project.id);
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

async function legacyGenerate(prompt){
  if(!prompt.trim()||generating)return;const userText=prompt.trim();const isRevision=awaitingConfirmation;if(isRevision){$$('.approval-card:not(.approved)').forEach(card=>{card.classList.add('superseded');card.querySelectorAll('button').forEach(button=>button.disabled=true);});}requirementRound=isRevision?requirementRound+1:1;lastPrompt=isRevision?`${lastPrompt}\n第 ${requirementRound} 轮补充与修订：${userText}`:userText;generating=true;awaitingConfirmation=false;$('#sendPrompt').disabled=true;
  $('#messages').insertAdjacentHTML('beforeend',`<div class="message user-message"><div class="bubble">${escapeHtml(userText)}</div></div><div class="message agent-message process"><div class="agent-avatar">✣</div><div class="bubble wide-bubble"><p class="message-label">REQUIREMENT CO-CREATION · ROUND ${requirementRound}</p><h3>${isRevision?'正在根据反馈更新文字方案':'系统正在分析需求并生成文字方案'}</h3><p>我们的重点是让需求真实、准确、可执行。现在只讨论方案，不会生成代码。</p><div class="step-card"><div class="step running"><span class="check">•</span><span>分析用户需求</span><small class="step-detail">理解中</small></div><div class="step"><span class="check">·</span><span>生成文字方案</span><small class="step-detail">等待</small></div><div class="step locked"><span class="check">◇</span><span>用户确认定稿</span><small class="step-detail">支持继续修改</small></div></div><div class="artifacts"></div></div></div>`);
  const msg=$('#messages');msg.scrollTop=msg.scrollHeight;const process=$('.process');const steps=[...process.querySelectorAll('.step')];const artifacts=process.querySelector('.artifacts');
  const complete=index=>{steps[index].classList.remove('running');steps[index].querySelector('.check').textContent='✓';steps[index].querySelector('.step-detail').textContent='完成';if(index===0){steps[1].classList.add('running');steps[1].querySelector('.step-detail').textContent='整理中';}};
  try{
    $('#generationStatus strong').textContent='正在理解需求';$('#generationStatus small').textContent='只分析需求，不会立即生成代码';
    const analyzed=await api('/api/generation/analyze',{method:'POST',body:JSON.stringify({prompt:lastPrompt})});currentAnalysis=analyzed.analysis;generationMode=analyzed.mode;complete(0);
    artifacts.insertAdjacentHTML('beforeend',`<section class="visual-artifact"><header><div><i>1</i><span><strong>系统对需求的理解</strong><small>产品目标、用户与使用路径</small></span></div><b>第 ${requirementRound} 轮</b></header>${requirementVisual(currentAnalysis,'需求概览')}</section>`);msg.scrollTop=msg.scrollHeight;
    $('#generationStatus strong').textContent='正在生成文字方案';$('#generationStatus small').textContent='把需求转成便于讨论和修改的落地方案';
    const documented=await api('/api/generation/prd',{method:'POST',body:JSON.stringify({prompt:lastPrompt,analysis:currentAnalysis})});currentPrd=documented.prd;generationMode=documented.mode;complete(1);steps[2].querySelector('.step-detail').textContent='等待你的确认';
    artifacts.insertAdjacentHTML('beforeend',`<section class="visual-artifact"><header><div><i>2</i><span><strong>可落地的文字方案</strong><small>功能、交互、边界与验收范围</small></span></div><b>等待反馈</b></header>${requirementVisual(currentPrd,'文字方案')}</section>`);
    const approval=document.createElement('section');approval.className='approval-card';approval.innerHTML=`<div class="approval-icon">↻</div><div><strong>继续完善，还是确认定稿？</strong><p>你可以直接用自然语言指出任何调整。系统会结合前面所有对话重新分析并给出下一版文字方案。</p><div class="revision-suggestions"><button>删除不需要的功能</button><button>补充一个关键流程</button><button>调整目标用户</button></div><div class="approval-actions"><button class="confirm-build">需求已定稿，开始构建</button><button class="revise-plan">输入修改意见</button></div></div>`;artifacts.appendChild(approval);
    approval.querySelector('.confirm-build').onclick=()=>buildConfirmed(approval,steps);approval.querySelector('.revise-plan').onclick=()=>{$('#promptInput').focus();$('#promptInput').placeholder='例如：删除统计功能，增加团队协作流程…';toast('输入修改意见后发送，系统会生成下一版方案');};approval.querySelectorAll('.revision-suggestions button').forEach(button=>button.onclick=()=>{$('#promptInput').value=button.textContent;$('#promptInput').focus();});
    awaitingConfirmation=true;$('#projectTitle').textContent=projectTitleFromPrompt(lastPrompt);await saveProject();process.classList.remove('process');
    $('#generationStatus strong').textContent=`需求共创 · 第 ${requirementRound} 轮`;$('#generationStatus small').textContent='可以继续修改，确认定稿后才进入构建';$('#promptInput').value='';msg.scrollTop=msg.scrollHeight;
  }catch(error){const active=steps.find(s=>s.classList.contains('running'));if(active){active.classList.remove('running');active.classList.add('error');active.querySelector('.check').textContent='!';}$('#generationStatus strong').textContent='需求整理失败';$('#generationStatus small').textContent=error.message;toast(error.message);
  }finally{$('#sendPrompt').disabled=false;generating=false;}
}

async function generate(prompt){
  if(!prompt.trim()||generating)return;
  const userText=prompt.trim();
  if(requirementStatus==='preview_ready'&&currentProjectId){await modifyGeneratedApp(userText);return;}
  const isFirst=requirementHistory.length===0||!lastPrompt;
  if(isFirst){
    lastPrompt=userText;requirementHistory=[];requirementState={};currentAnalysis='';currentPrd='';requirementRound=0;requirementStatus='clarifying';
  }else if(requirementStatus!=='clarifying'){
    requirementStatus='clarifying';currentPrd='';
  }
  $$('.decision-card:not(.completed),.approval-card:not(.approved)').forEach(card=>{
    card.classList.add('superseded');card.querySelectorAll('button').forEach(button=>button.disabled=true);
  });
  requirementRound+=1;requirementHistory.push({role:'user',content:userText});awaitingConfirmation=false;generating=true;$('#sendPrompt').disabled=true;
  $('#messages').insertAdjacentHTML('beforeend',`<div class="message user-message"><div class="bubble">${escapeHtml(userText)}</div></div><div class="message agent-message process"><div class="agent-avatar">✣</div><div class="bubble wide-bubble"><p class="message-label">PRODUCT DISCOVERY · ROUND ${requirementRound}</p><h3>${isFirst?'先由事实解析器读懂原文，再生成产品候选方案':'先识别本轮修正，再收敛产品方向'}</h3><p>事实解析、产品方案和 Build Readiness Gate 分阶段执行；只有真正影响产品方向的问题才会阻塞构建。</p><div class="step-card"><div class="step running"><span class="check">•</span><span>Fact Parser · 事实抽取与校验</span><small class="step-detail">解析中</small></div><div class="step"><span class="check">·</span><span>Product Proposal → EVALUATE_READINESS</span><small class="step-detail">等待解析结果</small></div><div class="step locked"><span class="check">◇</span><span>REQUIREMENT_READY → BUILD</span><small class="step-detail">由 Gate 决定</small></div></div><div class="artifacts"></div></div></div>`);
  const messages=$('#messages');messages.scrollTop=messages.scrollHeight;
  const process=$('.process');const steps=[...process.querySelectorAll('.step')];const artifacts=process.querySelector('.artifacts');
  try{
    $('#generationStatus strong').textContent='Fact Parser 运行中';$('#generationStatus small').textContent='只抽取事实、歧义、缺失字段和用户修正';
    const previousExtraction={...(requirementState.fact_extraction||{}),active_questions:Array.isArray(requirementState.questions)?requirementState.questions:[]};
    const parsed=await api('/api/generation/extract',{method:'POST',body:JSON.stringify({prompt:userText,previous_extraction:previousExtraction})});
    if(!parsed.validation?.passed)throw new Error('事实提取结果未通过程序校验');
    steps[0].classList.remove('running');steps[0].querySelector('.check').textContent='✓';steps[0].querySelector('.step-detail').textContent='完成';
    artifacts.insertAdjacentHTML('beforeend',`<section class="visual-artifact parser-artifact"><header><div><i>1</i><span><strong>Fact Parser · 事实抽取结果</strong><small>不生成模块、不补充痛点、不提出假设</small></span></div><b>已校验</b></header>${factExtractionVisual(parsed.extraction)}</section>`);
    steps[1].classList.add('running');steps[1].querySelector('.check').textContent='•';steps[1].querySelector('.step-detail').textContent='生成中';
    $('#generationStatus strong').textContent='Product Proposal 运行中';$('#generationStatus small').textContent='只读取已校验事实，生成 V0.1 候选产品方案';
    const analyzed=await api('/api/generation/propose',{method:'POST',body:JSON.stringify({extraction:parsed.extraction,previous_state:requirementState,round_number:requirementRound})});
    currentAnalysis=analyzed.analysis;requirementState=analyzed.state||{};requirementState.fact_extraction=parsed.extraction;generationMode=analyzed.mode;
    const buildReadiness=analyzed.build_readiness||requirementState.build_readiness||{};
    const isReady=buildReadiness.ready===true;
    requirementHistory.push({role:'assistant',content:currentAnalysis});
    steps[1].classList.remove('running');steps[1].querySelector('.check').textContent='✓';steps[1].querySelector('.step-detail').textContent='完成';
    artifacts.insertAdjacentHTML('beforeend',`<section class="visual-artifact"><header><div><i>2</i><span><strong>${isReady?'Product Brief · Minimum Sufficient Scope':'Product Proposal · V0.1 候选方案'}</strong><small>${isReady?'六个部分确认第一版做什么，不提前展开完整 PRD 和技术设计':'只基于已校验事实提出模块、建议和关键分歧'}</small></span></div><b>${isReady?'PROTOTYPE READY':`第 ${requirementRound} 轮`}</b></header>${isReady?productBriefVisual(requirementState.product_brief||{}):requirementStateVisual(requirementState)}</section>`);
    artifacts.querySelectorAll('.question-option').forEach(button=>button.onclick=()=>{
      const prefix=button.dataset.prefix||`问题 ${button.dataset.question}：`;
      const textarea=$('#promptInput');const current=textarea.value.trim();
      textarea.value=current?`${current}\n${prefix}${button.dataset.value}`:`${prefix}${button.dataset.value}`;
      textarea.focus();toast('已加入回答，可继续选择或补充原因');
    });
    const questions=Array.isArray(analyzed.questions)?analyzed.questions:[];
    const decision=document.createElement('section');decision.className='decision-card';
    if(!isReady&&questions.length){
      decision.innerHTML=`<div class="approval-icon">?</div><div><strong>请确认当前决策前沿的 ${questions.length} 个问题</strong><p>系统会查询可验证的产品事实；产品取舍仍由你决定。回答后会重新计算决策树，只展示刚刚解锁的下一层问题。</p><div class="approval-actions"><button class="answer-questions">回答当前问题</button><button class="draft-with-assumptions">接受当前候选方案，生成技术方案</button></div><small class="decision-note">在决策前沿清空并获得你的明确确认前，系统不会生成代码。</small></div>`;
      decision.querySelector('.answer-questions').onclick=()=>{
        $('#promptInput').placeholder='回答当前问题即可，例如：Q1：独立开发者和创业者，也可以补充选择原因…';$('#promptInput').focus();toast('回答后发送，我会更新决策树');
      };
      decision.querySelector('.draft-with-assumptions').remove();
    }else{
      decision.innerHTML=`<div class="approval-icon">✓</div><div><strong>需求已经足够清晰，可以开始生成第一版应用</strong><p>${escapeHtml(buildReadiness.reason||'核心产品方向已经稳定。')} 未确认的低优先级细节会作为 AI 假设保留，不再强制追问。</p><div class="approval-actions"><button class="draft-with-assumptions">开始构建</button><button class="answer-questions">继续完善需求</button></div>${Array.isArray(buildReadiness.nonBlockingMissingFields)&&buildReadiness.nonBlockingMissingFields.length?`<small class="decision-note">非阻塞缺失：${buildReadiness.nonBlockingMissingFields.map(escapeHtml).join('、')}</small>`:''}</div>`;
      decision.querySelector('.draft-with-assumptions').onclick=()=>startAgenticBuild(artifacts,steps,decision);
      decision.querySelector('.answer-questions').onclick=()=>{$('#promptInput').placeholder='可选：继续补充你希望调整的范围、流程或偏好…';$('#promptInput').focus();toast('继续完善是可选操作，不会阻止构建');};
    }
    artifacts.appendChild(decision);requirementStatus=isReady?'requirement_ready':'clarifying';awaitingConfirmation=true;
    $('#projectTitle').textContent=projectTitleFromPrompt(lastPrompt);await saveProject();process.classList.remove('process');
    $('#generationStatus strong').textContent=`产品需求收敛 · 第 ${requirementRound} 轮`;
    $('#generationStatus small').textContent=isReady?'需求已经足够生成 V0.1 Prototype':`等待确认 ${questions.length} 个阻塞分歧`;
    $('#promptInput').value='';messages.scrollTop=messages.scrollHeight;
  }catch(error){
    steps[0].classList.remove('running');steps[0].classList.add('error');steps[0].querySelector('.check').textContent='!';
    $('#generationStatus strong').textContent='需求分析失败';$('#generationStatus small').textContent=error.message;toast(error.message);
  }finally{generating=false;$('#sendPrompt').disabled=false;}
}

async function createRequirementDocument(artifacts,steps,decision,buildImmediately=false){
  if(generating)return;
  if(Array.isArray(requirementState.candidate_modules)){
    requirementState.candidate_modules=requirementState.candidate_modules.map(module=>
      module.priority==='删除'||module.priority==='后置'?module:{...module,priority:'V0.1已确认'}
    );
  }
  generating=true;decision.querySelectorAll('button').forEach(button=>button.disabled=true);
  steps[1].classList.add('running');steps[1].querySelector('.check').textContent='•';steps[1].querySelector('.step-detail').textContent='定稿中';
  $('#generationStatus strong').textContent='正在形成产品定稿';$('#generationStatus small').textContent='先确认 V0.1 范围，再按产品依据推导技术方案与验收标准';
  try{
    const documented=await api('/api/generation/prd',{method:'POST',body:JSON.stringify({prompt:lastPrompt,analysis:currentAnalysis,requirement_state:requirementState,history:requirementHistory,previous_state:requirementState,round_number:requirementRound})});
    currentPrd=documented.prd;generationMode=documented.mode;requirementHistory.push({role:'assistant',content:'已生成完整需求方案，等待用户确认。'});
    steps[1].classList.remove('running');steps[1].querySelector('.check').textContent='✓';steps[1].querySelector('.step-detail').textContent='完成';
    decision.classList.add('completed');decision.innerHTML=`<div class="approval-icon">✓</div><div><strong>产品需求已收敛</strong><p>系统已根据已确认的产品范围推导技术方案和验收标准，请审阅后决定是否构建。</p></div>`;
    artifacts.insertAdjacentHTML('beforeend',`<section class="visual-artifact requirement-document"><header><div><i>2</i><span><strong>产品定稿、技术方案与验收</strong><small>每项技术选择都应能回指已确认的产品需求</small></span></div><b>待确认</b></header>${requirementVisual(currentPrd,'产品与技术方案')}</section>`);
    const approval=document.createElement('section');approval.className='approval-card';approval.innerHTML=`<div class="approval-icon">→</div><div><strong>产品与技术方案是否可以定稿？</strong><p>只有你确认后 Builder Agent 才会生成代码。继续修改时，可以直接指出要保留、删除或后置的模块，以及技术判断不成立的原因。</p><div class="revision-suggestions"><button>删除一个候选模块</button><button>调整核心业务规则</button><button>修改技术范围判断</button></div><div class="approval-actions"><button class="confirm-build">方案已定稿，开始构建</button><button class="revise-plan">继续修改产品需求</button></div></div>`;
    artifacts.appendChild(approval);approval.querySelector('.confirm-build').onclick=()=>buildConfirmed(approval,steps);
    approval.querySelector('.revise-plan').onclick=()=>{$('#promptInput').placeholder='说明要修改的内容和原因，例如：增加管理员审核，因为普通用户提交后需要人工确认…';$('#promptInput').focus();toast('发送修改意见后会重新进入需求澄清');};
    approval.querySelectorAll('.revision-suggestions button').forEach(button=>button.onclick=()=>{$('#promptInput').value=button.textContent+'：';$('#promptInput').focus();});
    requirementStatus='document_ready';awaitingConfirmation=true;await saveProject();
    $('#generationStatus strong').textContent='产品与技术方案待确认';$('#generationStatus small').textContent='确认前不会生成任何代码';
    $('#messages').scrollTop=$('#messages').scrollHeight;
    if(buildImmediately)await buildConfirmed(approval,steps);
  }catch(error){
    steps[1].classList.remove('running');steps[1].classList.add('error');steps[1].querySelector('.check').textContent='!';steps[1].querySelector('.step-detail').textContent='失败';
    decision.querySelectorAll('button').forEach(button=>button.disabled=false);$('#generationStatus strong').textContent='方案生成失败';$('#generationStatus small').textContent=error.message;toast(error.message);
  }finally{generating=false;}
}

function buildEventVisual(events){
  return `<div class="build-progress">${events.map((event,index)=>`<article class="build-event ${String(event.state||'').toLowerCase()}"><i>${event.state==='FAILED'?'!':event.state==='PREVIEW_READY'?'✓':index+1}</i><div><strong>${escapeHtml(event.state||'BUILD')}</strong><p>${escapeHtml(event.message||'')}</p></div><small>${escapeHtml((event.at||'').split('T').pop()||'')}</small></article>`).join('')}</div>`;
}

async function startAgenticBuild(artifacts,steps,decision){
  if(generating)return;generating=true;decision.querySelectorAll('button').forEach(button=>button.disabled=true);
  requirementStatus='requirement_ready';await saveProject();
  if(!currentProjectId){generating=false;toast('请先保存项目');return;}
  const card=document.createElement('section');card.className='agentic-summary';card.innerHTML='<strong>Agentic App Generation</strong><p>正在创建真实 Workspace。进度来自后端 Build Job，不使用前端计时动画。</p><div class="build-progress"></div>';
  artifacts.appendChild(card);steps[2].classList.remove('locked');steps[2].classList.add('running');steps[2].querySelector('.check').textContent='•';
  $('#generationStatus strong').textContent='BUILD_SPEC_GENERATING';$('#generationStatus small').textContent='正在生成结构化 BuildSpec';
  try{
    await api('/api/agentic-builds',{method:'POST',body:JSON.stringify({project_id:currentProjectId,requirement_state:requirementState})});
    await pollAgenticBuild(card,steps,decision);
  }catch(error){card.insertAdjacentHTML('beforeend',`<p>${escapeHtml(error.message)}</p>`);generating=false;toast(error.message);}
}

async function pollAgenticBuild(card,steps,decision){
  clearTimeout(buildPollTimer);
  try{
    const status=await api(`/api/agentic-builds/${currentProjectId}`);
    const progress=card.querySelector('.build-progress');if(progress)progress.outerHTML=buildEventVisual(status.events||[]);
    $('#generationStatus strong').textContent=status.state;$('#generationStatus small').textContent=(status.events||[]).at(-1)?.message||'等待后端状态';
    if(status.state==='PREVIEW_READY'){
      const completedModification=requirementStatus==='modifying';
      generating=false;currentPreviewUrl=status.previewUrl;workspaceMode=true;requirementStatus='preview_ready';$('#codeEditor').readOnly=true;$('#applyCode').disabled=true;
      if(completedModification){requirementHistory.push({role:'assistant',content:`已完成应用修改：${pendingModification||'本轮局部修改'}，并重新构建 Preview。`});pendingModification='';}
      $('#previewFrame').src=`${currentPreviewUrl}?v=${Date.now()}`;await saveProject();await loadWorkspaceFiles();showView('preview');
      if(steps?.[2]){steps[2].classList.remove('running');steps[2].querySelector('.check').textContent='✓';steps[2].querySelector('.step-detail').textContent='PREVIEW_READY';}
      if(decision){decision.classList.add('completed');decision.innerHTML='<div class="approval-icon">✓</div><div><strong>真实应用已构建并运行</strong><p>右侧 Preview 来自 Generated Workspace。你可以继续输入自然语言进行局部修改。</p></div>';}
      toast('真实 Preview 已启动');return;
    }
    if(status.state==='FAILED'){generating=false;if(steps?.[2])steps[2].classList.add('error');card.insertAdjacentHTML('beforeend',`<p>${escapeHtml(status.error||'构建失败')}</p>`);toast('构建失败，请查看真实错误');return;}
    buildPollTimer=setTimeout(()=>pollAgenticBuild(card,steps,decision),700);
  }catch(error){generating=false;toast(error.message);}
}

async function restoreAgenticBuild(projectId){
  try{const status=await api(`/api/agentic-builds/${projectId}`);if(status.state==='PREVIEW_READY'){currentPreviewUrl=status.previewUrl;workspaceMode=true;requirementStatus='preview_ready';$('#codeEditor').readOnly=true;$('#applyCode').disabled=true;$('#previewFrame').src=`${currentPreviewUrl}?v=${Date.now()}`;await loadWorkspaceFiles();$('#generationStatus strong').textContent='PREVIEW_READY';$('#generationStatus small').textContent='真实 Workspace Preview 已恢复';}}catch{}
}

async function loadWorkspaceFiles(){
  if(!currentProjectId)return;const data=await api(`/api/agentic-builds/${currentProjectId}/files`);const tree=$('#fileTree');
  tree.innerHTML='<strong>WORKSPACE</strong>'+(data.files||[]).map(path=>`<button data-path="${escapeHtml(path)}">${escapeHtml(path)}</button>`).join('');
  tree.querySelectorAll('button').forEach(button=>button.onclick=async()=>{tree.querySelectorAll('button').forEach(x=>x.classList.remove('active'));button.classList.add('active');const file=await api(`/api/agentic-builds/${currentProjectId}/file?path=${encodeURIComponent(button.dataset.path)}`);$('#activeFile').textContent=file.path;$('#activeFileType').textContent='真实 Workspace · 只读';$('#codeEditor').value=file.content;updateLines();});
  const preferred=[...tree.querySelectorAll('button')].find(button=>button.dataset.path==='src/App.tsx')||tree.querySelector('button');if(preferred)preferred.click();
}

function postBuildIntent(text){
  if(/为什么|是什么|有哪些|如何|\?$|？$/.test(text)&&!/修改|改成|增加|添加|删除|移除|换成/.test(text))return 'ASK_ABOUT_PRODUCT';
  if(/需求|范围|用户/.test(text)&&!/修改|改成|增加|添加|删除|移除|颜色|背景/.test(text))return 'CLARIFY_REQUIREMENT';
  return 'MODIFY_PRODUCT';
}

async function modifyGeneratedApp(instruction){
  const intent=postBuildIntent(instruction);$('#promptInput').value='';
  requirementHistory.push({role:'user',content:instruction});
  $('#messages').insertAdjacentHTML('beforeend',`<div class="message user-message"><div class="bubble">${escapeHtml(instruction)}</div></div>`);
  if(intent==='ASK_ABOUT_PRODUCT'){const answer=requirementState.product_brief?.productDefinition?.[0]?.text||'当前应用来自已确认的 Product Brief。';requirementHistory.push({role:'assistant',content:answer});$('#messages').insertAdjacentHTML('beforeend',`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble"><p class="message-label">ASK_ABOUT_PRODUCT</p><p>${escapeHtml(answer)}</p></div></div>`);await saveProject();return;}
  if(intent==='CLARIFY_REQUIREMENT'){const answer='当前应用已经可运行。请说明你希望改变的页面、能力或流程，我会将它路由为局部修改。';requirementHistory.push({role:'assistant',content:answer});$('#messages').insertAdjacentHTML('beforeend',`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble"><p class="message-label">CLARIFY_REQUIREMENT</p><p>${answer}</p></div></div>`);await saveProject();return;}
  pendingModification=instruction;generating=true;requirementStatus='modifying';const wrapper=document.createElement('div');wrapper.className='message agent-message';wrapper.innerHTML='<div class="agent-avatar">✣</div><div class="bubble wide-bubble"><p class="message-label">MODIFY_PRODUCT</p><h3>正在定位相关 Workspace 文件</h3><section class="agentic-summary"><div class="build-progress"></div></section></div>';$('#messages').appendChild(wrapper);
  try{await api(`/api/agentic-builds/${currentProjectId}/modify`,{method:'POST',body:JSON.stringify({instruction})});await pollAgenticBuild(wrapper.querySelector('.agentic-summary'),[],null);}catch(error){generating=false;toast(error.message);}
}

async function buildConfirmed(approval,steps){
  if(generating||!currentPrd)return;generating=true;awaitingConfirmation=false;const confirm=approval.querySelector('.confirm-build');confirm.disabled=true;confirm.textContent='正在构建…';steps[2].classList.remove('locked');steps[2].classList.add('running');steps[2].querySelector('.check').textContent='•';steps[2].querySelector('span:nth-child(2)').textContent='确认后构建应用';steps[2].querySelector('.step-detail').textContent='编码中';
  $('#generationStatus strong').textContent='Builder Agent 运行中';$('#generationStatus small').textContent='正在生成并验证可运行的 HTML、CSS 与 JavaScript';
  try{const built=await api('/api/generation/build',{method:'POST',body:JSON.stringify({prompt:lastPrompt,prd:currentPrd})});if(!/<html[\s>]/i.test(built.code)||!/<script[\s>]/i.test(built.code))throw new Error('生成结果不完整，请重新构建');currentCode=built.code;generationMode=built.mode;requirementStatus='built';render();await saveProject();steps[2].classList.remove('running');steps[2].querySelector('.check').textContent='✓';steps[2].querySelector('.step-detail').textContent='完成';approval.classList.add('approved');approval.innerHTML=`<div class="approval-icon">✓</div><div><strong>最终需求已确认，应用构建完成</strong><p>第 ${requirementRound} 轮确认稿已转化为可运行应用并持久保存。</p></div>`;$('#messages').insertAdjacentHTML('beforeend',`<div class="message agent-message"><div class="agent-avatar">✣</div><div class="bubble"><p>需求已经准确落地。右侧应用现在可以直接运行，也可以切换到 <strong>Code</strong> 进一步调整实现细节。</p></div></div>`);$('#generationStatus strong').textContent='需求已落地';$('#generationStatus small').textContent='最终文字方案和可运行应用均已保存';showView('preview');toast('应用构建完成');}
  catch(error){steps[2].classList.remove('running');steps[2].classList.add('error');steps[2].querySelector('.check').textContent='!';steps[2].querySelector('.step-detail').textContent='失败';confirm.disabled=false;confirm.textContent='重试生成应用';$('#generationStatus strong').textContent='构建失败';$('#generationStatus small').textContent=error.message;toast(error.message);}
  finally{generating=false;$('#messages').scrollTop=$('#messages').scrollHeight;}
}
function showView(name){ $$('.view-tab').forEach(b=>b.classList.toggle('active',b.dataset.view===name)); $('#previewStage').classList.toggle('hidden',name!=='preview'); $('#codeStage').classList.toggle('hidden',name!=='code'); if(name==='code'){$('#codeEditor').focus();updateLines();} }

render();
$('#sendPrompt').onclick=()=>generate($('#promptInput').value);
$('#promptInput').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();generate(e.target.value)}});
$$('.suggestion').forEach(b=>b.onclick=()=>{ $('#promptInput').value=b.dataset.prompt; generate(b.dataset.prompt); });
$$('.view-tab').forEach(b=>b.onclick=()=>showView(b.dataset.view));
$$('.device').forEach(b=>b.onclick=()=>{$$('.device').forEach(x=>x.classList.remove('active'));b.classList.add('active');$('#browserFrame').style.width=b.dataset.width;});
$('#refreshPreview').onclick=()=>{if(currentPreviewUrl)$('#previewFrame').src=`${currentPreviewUrl}?v=${Date.now()}`;else render();toast('预览已刷新')};
$('#applyCode').onclick=async()=>{currentCode=$('#codeEditor').value;render();showView('preview');await saveProject();toast('代码已应用并保存')};
$('#codeEditor').addEventListener('input',()=>{$('#saveStatus').textContent='未应用更改';updateLines()});
$('#openPreview').onclick=()=>{if(currentPreviewUrl)window.open(currentPreviewUrl,'_blank');else{const blob=new Blob([currentCode],{type:'text/html'});window.open(URL.createObjectURL(blob),'_blank')}};
$('#regenerate').onclick=()=>generate('请重新审视当前需求，指出仍需调整或确认的关键内容。');
$('#clearChat').onclick=()=>location.reload();
$('#newProject').onclick=startNewConversation;
$$('.project-item').forEach(b=>b.onclick=()=>{currentProjectId=null;$$('.project-item').forEach(x=>x.classList.remove('active'));b.classList.add('active');$('#promptInput').value=b.dataset.prompt;$('#projectTitle').textContent=b.querySelector('strong').textContent;toast('项目需求已载入')});
$('#shareButton').onclick=()=>{navigator.clipboard?.writeText(location.href);toast('项目链接已复制')};
$('#deployButton').onclick=()=>toast('Demo 已可在本地分享预览');

let authStep='email';
let resendTimer=null;
let deliveryPollTimer=null;
let currentDeliveryId='';
function startCountdown(seconds=60){
  clearInterval(resendTimer); const button=$('#resendCode'); button.disabled=true;
  const update=()=>{if(seconds<=0){clearInterval(resendTimer);button.disabled=false;$('#countdown').textContent='';return;}$('#countdown').textContent=`(${seconds}s)`;seconds-=1;};
  update();resendTimer=setInterval(update,1000);
}
function resetEmailAuth(){
  authStep='email';$('#authEmail').disabled=false;$('#authCode').value='';$('#codeRow').classList.add('hidden');
  $('#devCode').classList.add('hidden');$('#devCode').textContent='';$('#authError').textContent='';$('#authDeliveryStatus').textContent='';$('#authDeliveryStatus').className='auth-delivery-status';
  currentDeliveryId='';clearInterval(deliveryPollTimer);
  $('#authSubmit').textContent='获取邮箱验证码';clearInterval(resendTimer);
}
function startDeliveryPolling(deliveryId){
  clearInterval(deliveryPollTimer);currentDeliveryId=deliveryId;if(!deliveryId)return;
  let checks=0;
  const check=async()=>{
    if(currentDeliveryId!==deliveryId||checks++>=60){clearInterval(deliveryPollTimer);return;}
    try{
      const status=await api(`/api/auth/email-code/status/${encodeURIComponent(deliveryId)}`);
      const node=$('#authDeliveryStatus');node.textContent=status.message;node.className='auth-delivery-status';
      if(status.status==='delivered'){node.classList.add('success');clearInterval(deliveryPollTimer);}
      if(['bounced','rejected','failed'].includes(status.status)){
        node.classList.add('warning');$('#authError').textContent=status.message;clearInterval(deliveryPollTimer);
        authStep='email';$('#authEmail').disabled=false;$('#codeRow').classList.add('hidden');$('#authSubmit').textContent='修改邮箱并重新发送';
      }
    }catch{clearInterval(deliveryPollTimer);}
  };
  check();deliveryPollTimer=setInterval(check,2000);
}
async function requestCode(){
  const email=$('#authEmail').value.trim();
  const data=await api('/api/auth/email-code',{method:'POST',body:JSON.stringify({email})});
  authStep='code';$('#authEmail').disabled=true;$('#codeRow').classList.remove('hidden');
  $('#authSubmit').textContent='验证并继续';$('#authCode').focus();startCountdown();
  if(data.dev_code){$('#devCode').classList.remove('hidden');$('#devCode').innerHTML=`本地开发验证码：<strong>${data.dev_code}</strong><br>配置 SMTP 后验证码将只发送到邮箱。`;}
  $('#authDeliveryStatus').textContent=data.message;$('#authDeliveryStatus').className='auth-delivery-status';
  if(data.delivery_status!=='development')startDeliveryPolling(data.delivery_id);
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
