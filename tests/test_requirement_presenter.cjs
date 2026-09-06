const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../frontend/app.js'), 'utf8');
const scope = vm.createContext({});
vm.runInContext(code.slice(code.indexOf('function escapeHtml'), code.indexOf('function requirementStateVisual')), scope);
const html = scope.factExtractionVisual({
  validated_facts: [{field:'target_users',value:'大学生',status:'explicit',id:'fact_001',confidence:.98}],
  unmapped_facts: [{claim:'像那种感觉'}],
  candidate_assumptions: [{claim:'可能需要提醒'}],
  validation: {validator:'internal-validator'}
});
for (const text of ['目标用户','大学生','待确认信息','AI 假设']) assert(html.includes(text));
for (const text of ['target_users','fact_001','confidence','internal-validator','[object Object]']) assert(!html.includes(text));
assert(scope.listItems([{fact_id:'fact_002',value:'学生'}]).includes('学生'));
assert(!scope.listItems([{value:'<script>alert(1)</script>'}]).includes('<script>'));
console.log('Requirement presenter rendering and escaping: passed');
