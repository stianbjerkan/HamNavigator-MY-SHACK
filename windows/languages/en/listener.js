'use strict';
// Separate module: capture/inference is local; this file only drives its interface.
const listenerUI = (()=>{
  let devices=[], session=null, busy=false, lastResults='', playerURL=null, devicesLoading=false, devicesLoaded=false;
  let current={running:false,processing:false,results:[],level_db:-90,peak_db:-90,message:"Select an audio source to get started.",model_ready:false};
  function render(data){
    current=data;
    $('#audio-status').textContent=data.message;
    $('#audio-error').textContent=data.error||'';
    $('#audio-level').value=data.level_db;
    $('#audio-level-label').textContent=data.level_db.toFixed(0)+' dBFS';
    const waiting=data.processing||!!data.model_task;
    $('#model-status').textContent=data.model_task==='download'?'Downloading '+data.model_percent+' %':
      data.model_task==='remove'?'Checking and removing …':data.model_ready?'Installed':'Not installed';
    $('#model-error').textContent=data.model_error||'';
    $('#model-download').hidden=data.model_ready||!!data.model_task;
    $('#model-remove').hidden=!data.model_ready||!!data.model_task;
    $('#model-cancel').hidden=data.model_task!=='download';
    $('#model-download').disabled=$('#model-remove').disabled=data.running||waiting;
    $('#model-cancel').disabled=false;
    $('#audio-start').disabled=data.running||waiting||!$('#audio-device').value||!data.model_ready;
    $('#audio-stop').disabled=!data.running;
    $('#audio-file-button').disabled=data.running||waiting||!data.model_ready;
    $('#audio-clear').disabled=data.running||waiting;
    for(const id of ['audio-device','audio-language','audio-gate','audio-filter','audio-devices-refresh'])$('#'+id).disabled=data.running||waiting;
    $('#audio-runtime').textContent=[data.model_ready?"Local speech model ready":"Speech model missing",data.device?"Source: "+data.device:'',data.dropped?data.dropped+" audio segments skipped because recognition could not keep up":'',data.peak_db>-1?"Audio is clipping – lower the input level":''].filter(Boolean).join(' · ');
    const key=JSON.stringify(data.results);
    if(key!==lastResults){
      lastResults=key;
      const suggestions=new Map();
      for(const result of data.results)for(const c of result.candidates){if(!suggestions.has(c.call))suggestions.set(c.call,{...c,time:result.time});}
      $('#audio-candidates').innerHTML=suggestions.size?[...suggestions.values()].slice(0,12).map(c=>`<button class="audio-candidate" data-heard-call="${esc(c.call)}"><strong>${esc(c.call)}</strong><span>${c.kind==='fonetisk'?"Interpreted from spelling":"Found in the text"} · ${esc(stamp(c.time))}</span><small>${esc(c.evidence)}</small></button>`).join(''):empty(data.results.length?"No clear callsigns found":"Waiting for radio speech","Read the text below or try a clearer audio segment.");
      $('#audio-transcripts').innerHTML=data.results.length?data.results.map(r=>`<div class="audio-transcript"><div><span class="small muted">${esc(stamp(r.time))} · ${r.duration} s · ${esc(r.source)}</span><p>${esc(r.text)}</p></div><button class="mini-button" data-audio-play="${esc(r.id)}">▶ Play</button></div>`).join(''):empty("No speech recognized yet","Select an audio source and start listening, or try a short WAV recording.");
    }
    $('#audio-use-call').disabled=!moduleEnabled('log');
    $('#audio-use-call').textContent=moduleEnabled('log')?"Use in a new contact":"Select the Logbook module first";
  }
  async function refreshDevices(){
    if(devicesLoading)return;
    devicesLoading=true;
    try{
    const result=await api('audio/devices',{});
    devices=result.devices;
    const chosen=$('#audio-device').selectedOptions[0]?.dataset.name||'';
    $('#audio-device').innerHTML="<option value=\"\">Select audio source …</option>"+devices.map(d=>`<option value="${d.id}" data-name="${esc(d.name)}">${d.loopback?"PC audio":"Audio input"} · ${esc(d.name)}</option>`).join('');
    const previous=devices.find(d=>d.name===chosen);
    if(previous)$('#audio-device').value=String(previous.id);
    if(!devices.length)throw new Error("No available audio inputs found in Windows.");
    devicesLoaded=true;
    $('#audio-error').textContent='';
    await poll();
    }finally{devicesLoading=false;}
  }
  async function poll(){
    if(busy)return;busy=true;
    try{
      if(session){
        if(moduleEnabled('listener'))await api('audio/heartbeat',{session});
        else{await api('audio/stop',{});session=null;}
      }
      const data=await api('audio/status');
      if(session&&!data.running&&!data.processing)session=null;
      render(data);
    }catch(error){$('#audio-status').textContent="Lost contact with the listener";$('#audio-error').textContent=error.message;}
    finally{busy=false;}
  }
  for(const operation of ['download','remove','cancel']){
    const button=$('#model-'+operation);
    button.onclick=action(async()=>{
      if(operation==='remove'&&!confirm(button.dataset.confirm))return;
      button.disabled=true;
      try{render(await api('audio/model',{action:operation}));}
      finally{await poll();}
    });
  }
  $('#audio-devices-refresh').onclick=action(refreshDevices);
  $('#audio-device').onchange=()=>render(current);
  $('#audio-start').onclick=action(async()=>{
    const selected=devices.find(d=>String(d.id)===$('#audio-device').value);
    if(!selected)throw new Error("Select the audio source the program should listen to.");
    $('#audio-start').disabled=true;
    try{
      const result=await api('audio/start',{device:selected.id,device_name:selected.name,language:$('#audio-language').value,gate:Number($('#audio-gate').value),filter:$('#audio-filter').checked});
      session=result.session;
    }finally{await poll();}
  });
  $('#audio-stop').onclick=action(async()=>{await api('audio/stop',{});session=null;await poll();});
  $('#audio-file-button').onclick=()=>$('#audio-file').click();
  $('#audio-file').onchange=action(async event=>{
    const file=event.target.files[0];if(!file)return;
    try{
      if(file.size>12000000)throw new Error("Select a WAV file smaller than 12 MB and no longer than 60 seconds.");
      const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
      for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
      await api('audio/file',{audio:btoa(binary),language:$('#audio-language').value,filter:$('#audio-filter').checked});
      await poll();
    }finally{event.target.value='';}
  });
  $('#audio-clear').onclick=action(async()=>{
    await api('audio/clear',{});
    $('#audio-player').pause();$('#audio-player').hidden=true;$('#audio-player').removeAttribute('src');
    if(playerURL){URL.revokeObjectURL(playerURL);playerURL=null;}
    $('#audio-confirm-call').value='';await poll();
  });
  document.addEventListener('click',action(async event=>{
    const selected=event.target.closest('[data-heard-call]');
    if(selected){$('#audio-confirm-call').value=selected.dataset.heardCall;$('#audio-confirm-call').focus();}
    const play=event.target.closest('[data-audio-play]');
    if(play){
      // Pause capture before replay so PC-loopback never transcribes its own clip.
      if(current.running){await api('audio/stop',{});session=null;await poll();throw new Error("Listening has stopped before playback. Press Play again when the last audio segment is complete.");}
      const response=await fetch('/api/audio/clip',{method:'POST',headers:{'Content-Type':'application/json','X-Radio-Token':token},body:JSON.stringify({id:play.dataset.audioPlay})});
      if(!response.ok){const error=await response.json();throw new Error(error.error);}
      if(playerURL)URL.revokeObjectURL(playerURL);
      playerURL=URL.createObjectURL(await response.blob());
      const player=$('#audio-player');player.src=playerURL;player.hidden=false;await player.play();
    }
  }));
  $('#audio-use-form').onsubmit=action(event=>{
    event.preventDefault();
    if(!moduleEnabled('log'))throw new Error("Select Logbook under Select modules first.");
    const call=$('#audio-confirm-call').value.trim().toUpperCase();
    if(!/^[A-Z0-9/]{3,32}$/.test(call)||!/[A-Z]/.test(call)||!/[0-9]/.test(call))throw new Error("Check the callsign.");
    openQso(null,call);
  });
  document.addEventListener('station-state-updated',()=>{render(current);});
  window.addEventListener('pagehide',()=>{
    if(session)fetch('/api/audio/stop',{method:'POST',headers:{'Content-Type':'application/json','X-Radio-Token':token},body:'{}',keepalive:true}).catch(()=>{});
  });
  // Hidden account/home pages must not probe audio hardware during startup.
  function visible(){return window.hnAuthorized===true && !document.hidden && $('#page-listener').classList.contains('active');}
  function opened(){if(!visible())return;poll();if(!devicesLoaded)refreshDevices().catch(error=>{$('#audio-error').textContent=error.message;});}
  document.addEventListener('hamnavigator-page-changed',opened);
  document.addEventListener('visibilitychange',opened);
  opened();
  setInterval(()=>{if(session||visible())poll();},2000);
  return {poll};
})();
