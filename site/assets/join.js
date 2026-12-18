(function(){
  var f=document.getElementById('joinForm'),m=document.getElementById('msg'),b=document.getElementById('joinBtn');
  if(!f||!m)return;
  f.noValidate=true;
  var q=/[?&]joined=([01])/.exec(location.search);
  if(q){m.className=q[1]==='1'?'ok':'bad';m.textContent=q[1]==='1'?'You are in! Your beta invite is on its way: check your inbox.':'That did not work. Check the address and the box, and try again.'}
  if(!window.fetch||!window.FormData)return;
  f.addEventListener('submit',function(e){
    e.preventDefault();
    var email=f.email.value.trim();
    if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)){m.className='bad';m.textContent='That email address does not look right.';f.email.focus();return}
    if(!f.consent.checked){m.className='bad';m.textContent='Tick the box so we may email you about the launch.';return}
    b.disabled=true;m.className='';m.textContent='Sending…';
    fetch(f.action,{method:'POST',body:new FormData(f),headers:{'Accept':'application/json'}})
      .then(function(r){return r.json().catch(function(){return{ok:false}})})
      .then(function(d){
        if(d&&d.ok){m.className='ok';m.textContent=d.already?'You were already on the list. See you soon.':'You are in! Your beta invite is on its way: check your inbox.';f.reset()}
        else{m.className='bad';m.textContent=(d&&d.error)||'That did not work. Try again in a minute.'}
      })
      .catch(function(){m.className='bad';m.textContent='No connection. Try again in a minute.'})
      .then(function(){b.disabled=false});
  });
})();
