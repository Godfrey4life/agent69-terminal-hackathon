const test=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const src=fs.readFileSync(__dirname+'/app.js','utf8'), ctx={marketFigure:value=>"$"+value};
vm.createContext(ctx);
let lex=function(name){const start=src.indexOf('function '+name+'(');const end=src.indexOf('\n}',start)+2;return src.slice(start,end);};
vm.runInContext(lex('screenPools')+'\n'+lex('tokenAgeText')+'\n'+lex('capDisplay'),ctx);
const now=1700000000000;
const g={market_cap:"1000000",fdv:"2000000",liquidity:"25000",change_24h:"10",volume_24h:"100000"};
const run=(r,s)=>ctx.screenPools([r],new Map(),new Set([s]),now).length;
test('low caps use reported market cap, not FDV, and enforce liquidity',()=>{
 assert.equal(run(g,'gems'),1);
 assert.equal(run({...g,market_cap:null,fdv:"50000"},'gems'),0);
 assert.equal(run({...g,liquidity:"24999"},'gems'),0);
});
test('trending requires both measured positive change and volume',()=>{
 assert.equal(run(g,'trending'),1);
 assert.equal(run({...g,change_24h:"-12"},'trending'),0);
 assert.equal(run({...g,volume_24h:null},'trending'),0);
});
test('token age uses verified creation or a clearly marked minimum from the pool',()=>{
 assert.equal(ctx.tokenAgeText({created_at:new Date(now-3600000).toISOString()},now),'≥ 1h');
 assert.equal(ctx.tokenAgeText({},now),'Unavailable');
 assert.equal(ctx.tokenAgeText({token_created_at:1699996400,token_creation_source:"Solana mint initialization"},now),'1h');
});
test('cap display distinguishes provider cap, estimated total supply value and FDV',()=>{
 assert.equal(ctx.capDisplay({market_cap:"100",estimated_market_cap:"200",fdv:"300"}),"$100");
 assert.equal(ctx.capDisplay({market_cap:null,estimated_market_cap:"200",fdv:"300"}),"Est. $200");
 assert.equal(ctx.capDisplay({fdv:"300"}),"FDV $300");
});
