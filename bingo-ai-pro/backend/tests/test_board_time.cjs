const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../static/distribution.html'), 'utf8');
const preamble = html.slice(html.indexOf('function nextTime('), html.indexOf('function renderSixDraws('));
const schedule = html.slice(html.indexOf('function scheduledOfficialDrawTime('), html.indexOf('async function fetchOfficialJson('));
const detector = html.slice(html.indexOf('function matchesSlot('), html.indexOf('// Recover prior slots'));
const ctx = vm.createContext({});
vm.runInContext("const pad=n=>String(n).padStart(2,'0');\n" + preamble + schedule + detector, ctx);
const {cleanTime, scheduledOfficialDrawTime, normalizeOfficialDraw, matchesSlot} = ctx;

test('annual rollover with 2026 historical and 2027 new-year issues', () => {
  assert.equal(scheduledOfficialDrawTime('115074095','2026-12-31'),'2026-12-31T15:55:00.000Z');
  assert.equal(scheduledOfficialDrawTime('116000001','2027-01-01'),'2026-12-31T23:05:00.000Z');
  assert.equal(scheduledOfficialDrawTime('116000067','2027-01-01'),'2027-01-01T04:35:00.000Z');
  assert.equal(scheduledOfficialDrawTime('116000203','2027-01-01'),'2027-01-01T15:55:00.000Z');
  assert.equal(scheduledOfficialDrawTime('116000204','2027-01-02'),'2027-01-01T23:05:00.000Z');
  assert.equal(scheduledOfficialDrawTime('118000001','2029-01-01'),'2028-12-31T23:05:00.000Z');
  for(const issue of ['115074096','116000000','116000204','116000001.0','bad']) assert.equal(scheduledOfficialDrawTime(issue,'2027-01-01'),null);
  assert.equal(scheduledOfficialDrawTime('117000001','2028-02-30'),null);
});

test('placeholder history timestamps render, and official detector accepts 2027 slot', () => {
  const raw = {drawTerm:116000067,dDate:'0001-01-01T00:00:00',bigShowOrder:Array.from({length:20},(_,i)=>i+1),bullEyeTop:'09'};
  const row = normalizeOfficialDraw(raw,'2027-01-01');
  assert.equal(row.draw_time,'2027-01-01T04:35:00.000Z');
  assert.equal(cleanTime(row.draw_time,row.issue,'2027-01-01'),'12:35');
  assert.equal(cleanTime(null,row.issue,'2027-01-01'),'12:35');
  assert.equal(cleanTime(raw.dDate,row.issue,'2027-01-01'),'12:35');
  assert.equal(matchesSlot(row,'2027-01-01',Date.parse('2027-01-01T04:35:00Z')),true);
  assert.equal(matchesSlot(row,'2027-01-01',Date.parse('2027-01-01T04:30:00Z')),false);
  assert.equal(normalizeOfficialDraw({...raw,dDate:'2027-01-01T12:35:00'},'2027-01-01').draw_time,row.draw_time);
});

test('PostgreSQL and ISO UTC timestamps display in Taipei without browser-specific parsing', () => {
  for (const ts of ['2027-01-01 04:35:00+00','2027-01-01 04:35:00+0000','2027-01-01T04:35:00+00:00','2027-01-01T04:35:00Z','2027-01-01T12:35:00+08:00','2027-01-01T04:35:00']) {
    assert.equal(cleanTime(ts,'116000067','2027-01-01'),'12:35',ts);
  }
  assert.equal(cleanTime('2026-12-31 15:55:00+00','115074095','2026-12-31'),'23:55');
  assert.equal(cleanTime(null,'116000204','2027-01-01'),'—');
  assert.equal(cleanTime('99:99','116000067','2027-01-01'),'12:35');
});
