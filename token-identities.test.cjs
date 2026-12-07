const test=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const s=fs.readFileSync(__dirname+'/app.js','utf8');
class Node {
 constructor(){this.children=[];this.textContent='';this.handlers={};this.dataset={};this.classList={add:()=>this.loaded=true,remove:()=>this.loaded=false};}
 append(x){x.parent=this;this.children.push(x);}
 setAttribute(){}
 addEventListener(k,f){this.handlers[k]=f;}
 remove(){this.parent.children=this.parent.children.filter(x=>x!==this);}
}
function env(markets=[]){
 const scope={markets,document:{createElement:()=>new Node()},timeLabel:()=>{}};
 vm.createContext(scope);
 vm.runInContext(s.slice(s.indexOf('function append('),s.indexOf('function marketFigure'))+
 s.slice(s.indexOf('function displayName('),s.indexOf('function priceText'))+
 s.slice(s.indexOf('function badge('),s.indexOf('function shortId'))+
 s.slice(s.indexOf('function drawDaily('),s.indexOf('async function load()')),scope);
 return scope;
}
test('market badge starts with ticker initials and restores them on image error',()=>{
 const ctx=env(),parent=new Node();
 const badge=ctx.badge(parent,{token:{ticker:'REAL',logo_url:'https://assets.geckoterminal.com/exact'}});
 assert.equal(badge.textContent,'RE');assert.equal(badge.children[0].referrerPolicy,'no-referrer');
 badge.children[0].handlers.load();assert.equal(badge.loaded,true);
 badge.children[0].handlers.error();assert.equal(badge.children.length,0);assert.equal(badge.loaded,false);
});
test('older daily card keeps exact stored mint ticker and logo',()=>{
 const ctx=env([{pool:'pool',mint:'different',token:{ticker:'WRONG',logo_url:'wrong'}}]),parent=new Node();
 ctx.drawDaily(parent,{journal:{decisions:[{pool:'pool',mint:'right',status:'available',recommendation:'watch',observed_at:Math.floor(Date.now()/1000),token:{ticker:'RIGHT',logo_url:'https://assets.geckoterminal.com/right'}}]}});
 const header=parent.children[1].children[0].children[0];
 assert.equal(header.children[1].textContent,'RIGHT');assert.equal(header.children[1].title,'right');
 assert.equal(header.children[0].children[0].src,'https://assets.geckoterminal.com/right');
});