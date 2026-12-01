/* Synthetic lab only. */
const ClubLabContact=(()=>{
const key='club-lab-contact-r3',day=86400000;
const load=()=>{try{return JSON.parse(sessionStorage.getItem(key)||'null')||{sent:[],reports:[],accepted:[]}}catch(e){return {sent:[],reports:[],accepted:[]}}};
const save=s=>sessionStorage.setItem(key,JSON.stringify(s));
const recent=()=>load().sent.filter(x=>Date.now()-x.at<day),count=()=>recent().length;
const pending=name=>load().sent.some(x=>x.name===name&&!x.closed&&Date.now()-x.at<7*day);
const explanation=()=>count()>=3?'Лимит приглашений исчерпан (3 из 3). Следующее приглашение: '+new Date(Math.min(...recent().map(x=>x.at))+day).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+'.':'Приглашение уже отправлено или знакомство состоялось.';
function send(name,topic){let s=load();if(count()>=3||pending(name)||s.accepted.includes(name))return false;s.sent.push({name,topic,at:Date.now(),closed:false});save(s);return true}
function close(name){let s=load();s.sent.forEach(x=>{if(x.name===name)x.closed=true});save(s)}
function accept(name){let s=load();if(!s.accepted.includes(name))s.accepted.push(name);s.sent.forEach(x=>{if(x.name===name)x.closed=true});save(s)}
const reported=name=>load().reports.includes(name);
function report(name){let s=load();if(s.reports.includes(name))return false;s.reports.push(name);save(s);return true}
return {load,count,pending,explanation,send,close,accept,reported,report,reset:()=>sessionStorage.removeItem(key)};
})();