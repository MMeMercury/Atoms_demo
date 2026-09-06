const fs=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
let requests=[],modifications=[],cards=[],prediction;
const scope=vm.createContext({
  currentProjectId:null,requirementStatus:'clarifying',requirementState:{},
  api:async (url,options)=>{requests.push({url,payload:JSON.parse(options.body)});return prediction;},
  modifyGeneratedApp:async (...args)=>modifications.push(args),
  escapeHtml:text=>text.replaceAll('<','&lt;'),
  document:{createElement:()=>({innerHTML:'',querySelectorAll:()=>[]})},
  $:()=>({appendChild:card=>cards.push(card)}),
});
vm.runInContext(code.slice(code.indexOf('function intentChoice('),code.indexOf('async function generate(prompt')),scope);
(async()=>{
  prediction={primary_intent:'REQUIREMENT'};
  assert.equal(await scope.routeUserInput('做一个任务工具'),true);
  assert.equal(modifications.length,0);
  prediction={primary_intent:'UNKNOWN'};
  assert.equal(await scope.routeUserInput('继续'),false);
  assert(cards.at(-1).innerHTML.includes('梳理需求'));
  assert(cards.at(-1).innerHTML.includes('处理代码'));
  prediction={primary_intent:'CODING'};
  assert.equal(await scope.routeUserInput('修复页面白屏'),false);
  assert.equal(modifications.length,0);
  assert(cards.at(-1).innerHTML.includes('没有可修改的工作区'));
  scope.requirementStatus='preview_ready';scope.currentProjectId=7;
  assert.equal(await scope.routeUserInput('修复页面白屏'),false);
  assert.deepEqual(modifications[0],['修复页面白屏',true]);
  assert.equal(requests.at(-1).payload.project_id,7);
  await scope.routeUserInput('解释这个函数');
  assert.equal(modifications.length,1);
  assert(cards.at(-1).innerHTML.includes('尚未接入'));
  prediction={primary_intent:'REQUIREMENT'};
  assert.equal(await scope.routeUserInput('修改需求范围'),true);
  assert.equal(modifications.length,1);
  await scope.routeUserInput('继续','REQUIREMENT');
  assert.equal(requests.at(-1).payload.selected_intent,'REQUIREMENT');
  scope.api=async()=>{throw new Error('offline');};
  await assert.rejects(scope.routeUserInput('修复页面白屏'),/offline/);
  assert.equal(modifications.length,1);
  console.log('Intent workflow: requirement, coding, unknown, readiness guard, explicit choice, API failure passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
