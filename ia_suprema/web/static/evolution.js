(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = {overview:null,cycles:[],knowledge:[],baselines:[],mutations:[],graph:[],selectedCycle:null,runner:null,diagnostics:null,diagnosticsLoading:false};
  const areaNames = {
    conversation:"Conversação e compreensão",reasoning:"Raciocínio e planejamento",
    tools:"Uso de ferramentas",memory:"Memória e aprendizagem",coding:"Programação, arquivos e Git",
    research:"Pesquisa e conhecimento",agents:"Agentes e missões",control:"Computador e Android",
    multimodal:"Voz e multimodalidade",safety:"Segurança e confiabilidade"
  };
  const stateNames={planned:"Planejado",running:"Em execução",accepted:"Aprovado",rejected:"Rejeitado",inconclusive:"Inconclusivo"};
  const viewNames={home:"Visão geral",experiments:"Experimentos",knowledge:"Base de conhecimento",graph:"EvoGraph",mutations:"Mutações",metrics:"Métricas",models:"Modelos e baselines"};
  function escapeHtml(value){
    return String(value==null?"":value).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }
  function toast(message,error){
    const node=document.createElement("div");node.className="toast"+(error?" error":"");node.textContent=message;
    $("#toastRegion").appendChild(node);setTimeout(()=>node.remove(),4200);
  }
  async function api(url,options){
    options=options||{};
    const config={
      credentials:"include",
      cache:"no-store",
      method:options.method||"GET",
      headers:Object.assign({"Accept":"application/json","Content-Type":"application/json"},options.headers||{})
    };
    if(options.body!==undefined)config.body=options.body;
    const response=await fetch(url,config);
    const data=await response.json().catch(()=>({}));
    if(response.status===401&&url!=="/api/login"){
      showLogin();
      throw new Error(data.detail||"Sua sessão expirou. Entre novamente.");
    }
    if(!response.ok)throw new Error(data.detail||("Falha HTTP "+response.status+"."));
    return data;
  }
  function showLogin(){
    $("#app").classList.add("hidden");
    $("#loginScreen").classList.remove("hidden");
    $("#loginError").textContent="";
    window.setTimeout(()=>$("#passwordInput").focus(),0);
  }
  function showApp(){
    $("#loginScreen").classList.add("hidden");
    $("#app").classList.remove("hidden");
  }
  async function login(event){
    event.preventDefault();
    const errorNode=$("#loginError");
    const button=$("#loginForm button[type='submit']");
    const password=$("#passwordInput").value;
    errorNode.textContent="";
    if(location.protocol!=="https:"){
      errorNode.textContent="Abra o Evolution Engine pelo endereço HTTPS do servidor. A sessão protegida exige HTTPS.";
      return;
    }
    if(!password){
      errorNode.textContent="Digite a senha do servidor.";
      return;
    }
    button.disabled=true;
    button.textContent="Verificando…";
    try{
      await api("/api/login",{method:"POST",body:JSON.stringify({password})});
      await api("/api/status");
      $("#passwordInput").value="";
      showApp();
      await refresh();
      toast("Sessão autenticada. Evolution Engine conectado.");
    }catch(error){
      showLogin();
      errorNode.textContent=error.message==="Failed to fetch"
        ?"Não foi possível alcançar o servidor. Confira a conexão HTTPS local."
        :error.message;
    }finally{
      button.disabled=false;
      button.innerHTML='Entrar <span aria-hidden="true">↗</span>';
    }
  }
  function switchView(view){
    if(!viewNames[view])return;
    document.querySelectorAll(".view").forEach(node=>node.classList.add("hidden"));
    $("#view-"+view).classList.remove("hidden");
    document.querySelectorAll("[data-view]").forEach(node=>node.classList.toggle("active",node.dataset.view===view));
    $("#crumb").textContent=viewNames[view];
    if(view==="experiments")renderCycles();
    if(view==="knowledge")renderKnowledge();
    if(view==="graph")renderGraph();
    if(view==="mutations")renderMutations();
    if(view==="metrics")renderMetrics();
  }
  function populateAreas(){
    const options=Object.keys(areaNames).map(id=>'<option value="'+id+'">'+escapeHtml(areaNames[id])+'</option>').join("");
    ["#cycleArea","#areaFilter","#knowledgeArea"].forEach(selector=>{
      const node=$(selector);if(!node)return;
      node.innerHTML=(selector==="#areaFilter"?'<option value="">Todas as áreas</option>':"")+options;
    });
  }
  function renderRunner(){
    const runner=state.runner||{};
    const labels={starting:"INICIANDO",running:"EM EXECUÇÃO",delegating:"AGENTES ATIVOS",agent_permission:"AGUARDANDO AUTORIZAÇÃO",stopping:"PARANDO",completed:"CONCLUÍDO",failed:"FALHA",stopped:"PARADO"};
    const active=runner.active===true;
    const visibleState=runner.stage==="agent_permission"?"agent_permission":(runner.stage==="delegating"?"delegating":runner.state);
    const label=labels[visibleState]||"AGUARDANDO";
    const stateNode=$("#runnerStateLabel");
    if(stateNode)stateNode.textContent=label;
    const runButton=$("#runAutonomousButton"),stopButton=$("#stopAutonomousButton");
    if(runButton)runButton.disabled=active;
    if(stopButton)stopButton.disabled=!active;
    const agentToggle=$("#runnerUseAgents");
    if(agentToggle)agentToggle.disabled=active;
    const cycleSelect=$("#runnerMaxCycles");
    if(cycleSelect){cycleSelect.disabled=active||Boolean(agentToggle&&agentToggle.checked);if(agentToggle&&agentToggle.checked)cycleSelect.value="1";}
    const message=$("#runnerMessage"),progress=$("#runnerProgress");
    if(message)message.textContent=runner.message||"A Luma está pronta para executar ciclos autônomos.";
    if(progress){
      const cycle=runner.current_cycle?"Ciclo atual: #"+String(runner.current_cycle).padStart(4,"0")+". ":"";
      const done=Number(runner.cycles_completed||0),requested=Number(runner.cycles_requested||0);
      const count=requested?"Concluídos nesta execução: "+done+"/"+requested+". ":"";
      const score=typeof runner.best_accuracy_pct==="number"?"Melhor precisão: "+runner.best_accuracy_pct.toLocaleString("pt-BR")+"%. ":"";
      const decision=runner.last_decision?"Resultado do ciclo: "+(stateNames[runner.last_decision]||runner.last_decision)+". ":"";
      const error=runner.state==="failed"&&runner.last_error?"Detalhe: "+runner.last_error:"";
      progress.textContent=cycle+count+score+decision+error;
    }
  }
  function renderDiagnostics(){
    const data=state.diagnostics;
    const label=$("#diagnosticsStateLabel");
    const message=$("#diagnosticsMessage");
    const agentList=$("#diagnosticsAgents");
    const memoryBox=$("#diagnosticsMemory");
    const voiceBox=$("#diagnosticsVoice");
    const controlBox=$("#diagnosticsControl");
    const button=$("#refreshEvolutionDiagnostics");
    if(button)button.disabled=state.diagnosticsLoading===true;
    if(!data){
      if(label)label.textContent=state.diagnosticsLoading?"VERIFICANDO":"NÃO VERIFICADO";
      if(message)message.textContent=state.diagnosticsLoading?"Verificando agentes e pré-requisitos sem executar ações físicas.":"O diagnóstico é executado sob demanda; não inicia o portal KDE nem envia comandos ao Android.";
      return;
    }
    if(label){
      label.textContent=data.multiagent_ready?"EQUIPE PRONTA":"BLOQUEADO";
      label.className="connection-pill "+(data.multiagent_ready?"diagnostic-ready":"diagnostic-blocked");
    }
    if(message){
      const blockers=Array.isArray(data.blockers)?data.blockers:[];
      message.textContent=(data.message||"Diagnóstico concluído.")+(blockers.length?" "+blockers.join(" "):"");
    }
    if(agentList){
      const agents=Array.isArray(data.agents)?data.agents:[];
      agentList.innerHTML=agents.map(agent=>{
        const ready=agent.ready===true;
        const status=ready?"HANDSHAKE OK":(agent.status==="missing"?"NÃO INSTALADO":(agent.status==="timeout"?"TIMEOUT":"INDISPONÍVEL"));
        const detail=agent.detail||"Sem detalhes adicionais.";
        return '<div class="diagnostic-row"><div><strong>'+escapeHtml(agent.id)+'</strong><small>'+escapeHtml(agent.protocol||"")+'</small><small>'+escapeHtml(detail)+'</small></div><span class="diagnostic-status '+(ready?"ready":"blocked")+'">'+status+'</span></div>';
      }).join("")||'<span class="muted">Nenhum conector foi detectado.</span>';
    }
    if(memoryBox){
      const memory=data.memory||{};
      const model=data.model||{};
      const status=memory.enforced===true?"CONFIRMADO":"NÃO CONFIRMADO";
      const usage=typeof memory.limit_mib==="number"?Math.round(memory.limit_mib)+" MiB":"sem limite detectado";
      const swap=typeof memory.swap_limit_mib==="number"?memory.swap_limit_mib+" MiB":"não verificado";
      const modelStatus=model.online===true?"API ATIVA":(model.can_start===true?"INÍCIO AUTOMÁTICO":"INDISPONÍVEL");
      const modelClass=model.available===true?"ready":"blocked";
      const modelDetail=model.reason||"Estado do modelo local não verificado.";
      const modelEndpoint=model.endpoint||"http://127.0.0.1:12345";
      memoryBox.innerHTML='<div class="diagnostic-row"><div><strong>Modelo local · llama-server</strong><small>'+escapeHtml(modelDetail)+'</small><small>'+escapeHtml(modelEndpoint)+'</small></div><span class="diagnostic-status '+modelClass+'">'+modelStatus+'</span></div><div class="diagnostic-row"><div><strong>Limite compartilhado</strong><small>'+escapeHtml(memory.reason||"")+'</small></div><span class="diagnostic-status '+(memory.enforced?"ready":"blocked")+'">'+status+'</span></div><div class="diagnostic-row"><div><strong>MemoryMax</strong></div><span>'+escapeHtml(usage)+'</span></div><div class="diagnostic-row"><div><strong>Swap máximo</strong></div><span>'+escapeHtml(swap)+'</span></div>';
    }
    if(voiceBox){
      const voice=data.voice||{};
      const count=typeof voice.available_samples==="number"&&typeof voice.required_samples==="number"?voice.available_samples+"/"+voice.required_samples+" gravações":"";
      voiceBox.innerHTML='<div class="diagnostic-row"><div><strong>Benchmark local</strong><small>'+escapeHtml(voice.reason||"")+'</small><small>'+escapeHtml(count)+'</small></div><span class="diagnostic-status '+(voice.ready?"ready":"blocked")+'">'+(voice.ready?"PRONTO":"AGUARDANDO")+'</span></div>';
    }
    if(controlBox){
      const control=data.control||{};
      const desktop=control.desktop||{};
      const accessibility=desktop.accessibility||{};
      const portal=desktop.visual_portal||{};
      const android=control.android||{};
      const accessStatus=accessibility.ready_for_opt_in_inspection?"PRONTO PARA TESTE":(accessibility.opt_in_enabled?"DEPENDÊNCIAS AUSENTES":"OPT-IN NECESSÁRIO");
      const portalStatus=portal.prerequisites_ready?"PRÉ-REQUISITOS OK":"BLOQUEADO";
      const androidStatus=android.command_bridge_ready?"HEARTBEAT ATIVO":"CELULAR DESCONECTADO";
      const consentNotice=portal.fresh_kde_consent_required===true?"Consentimento KDE necessário para iniciar uma nova sessão.":"Estado de consentimento não verificado.";
      const accessClass=accessibility.ready_for_opt_in_inspection?"ready":"blocked";
      const portalClass=portal.prerequisites_ready?"ready":"blocked";
      const androidClass=android.command_bridge_ready?"ready":"blocked";
      const components=portal.components||{};
      const available=Object.values(components).filter(Boolean).length;
      const total=Object.keys(components).length;
      const androidCaps=[
        android.accessibility_actions_ready?"Acessibilidade habilitada":"Acessibilidade desligada",
        android.notification_actions_ready?"Leitor de notificações habilitado":"Leitor de notificações desligado"
      ].join(" · ");
      const devices=typeof android.connected_device_count==="number"?android.connected_device_count+"/"+Number(android.paired_device_count||0)+" conectados":"";
      controlBox.innerHTML=
        '<div class="diagnostic-row"><div><strong>Desktop · AT-SPI</strong><small>'+escapeHtml(accessibility.reason||"")+'</small><small>Árvore de acessibilidade não consultada.</small></div><span class="diagnostic-status '+accessClass+'">'+accessStatus+'</span></div>'+
        '<div class="diagnostic-row"><div><strong>Desktop · portal visual</strong><small>'+escapeHtml(portal.reason||"")+'</small><small>'+available+'/'+total+' pré-requisitos presentes · '+escapeHtml(consentNotice)+'</small></div><span class="diagnostic-status '+portalClass+'">'+portalStatus+'</span></div>'+
        '<div class="diagnostic-row"><div><strong>Android · companion</strong><small>'+escapeHtml(android.reason||"")+'</small><small>'+escapeHtml(devices)+' · '+escapeHtml(androidCaps)+'</small></div><span class="diagnostic-status '+androidClass+'">'+androidStatus+'</span></div>'+
        '<div class="diagnostic-row"><div><strong>Execução física</strong><small>O diagnóstico não iniciou portal, não leu a tela e não enviou comandos.</small></div><span class="diagnostic-status blocked">NÃO TESTADA</span></div>';
    }
  }
  async function refreshDiagnostics(showToast){
    const button=$("#refreshEvolutionDiagnostics");
    state.diagnostics=null;
    state.diagnosticsLoading=true;
    renderDiagnostics();
    try{
      state.diagnostics=await api("/api/evolution/diagnostics");
      renderDiagnostics();
      if(showToast!==false)toast(state.diagnostics.multiagent_ready?"Agentes, modelo local e limite de memória confirmados.":"Diagnóstico concluído; veja os bloqueios no painel.",!state.diagnostics.multiagent_ready);
      return state.diagnostics;
    }catch(error){
      if(showToast!==false)toast(error.message,true);
      throw error;
    }finally{
      state.diagnosticsLoading=false;
      if(button)button.disabled=false;
      renderDiagnostics();
    }
  }
  async function refreshRunner(){
    try{
      const previousState=state.runner&&state.runner.state;
      const next=await api("/api/evolution/runner");
      state.runner=next;
      renderRunner();
      const wasActive=["starting","running","stopping"].includes(previousState);
      const isFinished=["completed","failed","stopped"].includes(next.state);
      // The runner status is polled separately; reload the lab ledger exactly
      // when an active execution transitions to a terminal state.
      if(wasActive&&isFinished)await refreshDashboard();
    }catch(error){if(!/Sessão expirada/i.test(error.message))console.warn("Evolution runner:",error.message);}
  }
  async function startAutonomous(){
    const button=$("#runAutonomousButton");
    if(button)button.disabled=true;
    const useAgents=$("#runnerUseAgents").checked;
    const maxCycles=useAgents?1:(Number($("#runnerMaxCycles").value)||1);
    try{
      if(useAgents){
        const diagnostics=await refreshDiagnostics(false);
        if(!diagnostics.multiagent_ready){
          const detail=(diagnostics.blockers||[]).join(" ");
          throw new Error((diagnostics.message||"Equipe multiagente não pronta.")+" "+detail);
        }
      }
      state.runner=await api("/api/evolution/runner/start",{method:"POST",body:JSON.stringify({max_cycles:maxCycles,use_agents:useAgents})});
      toast(useAgents?"Ciclo multiagente iniciado.":"Executor autônomo iniciado.");renderRunner();await refreshRunner();
    }catch(error){toast(error.message,true);if(button)button.disabled=false;}
  }
  async function stopAutonomous(){
    const button=$("#stopAutonomousButton");
    if(button)button.disabled=true;
    try{state.runner=await api("/api/evolution/runner/stop",{method:"POST",body:"{}"});toast("Solicitação de parada enviada.");renderRunner();}
    catch(error){toast(error.message,true);if(button)button.disabled=false;}
  }
  function renderOverview(){
    const o=state.overview||{};
    $("#completedCycles").textContent=o.completed_cycles||0;
    $("#experimentNavCount").textContent=(o.planned||0)+(o.running||0);
    $("#targetCycles").textContent=(o.target_cycles||1500).toLocaleString("pt-BR");
    $("#completionPct").textContent=(o.completion_pct||0).toLocaleString("pt-BR")+"%";
    $("#bestFitness").textContent=o.best_fitness_pct==null?"—":Number(o.best_fitness_pct).toLocaleString("pt-BR",{maximumFractionDigits:1})+"%";
    $("#evaluationsTotal").textContent=(o.evaluations_total||0).toLocaleString("pt-BR");
    $("#knowledgeItems").textContent=o.knowledge_items||0;
    $("#progressLabel").textContent=(o.completed_cycles||0)+" / "+(o.target_cycles||1500).toLocaleString("pt-BR");
    $("#mainProgress").style.width=Math.min(100,o.completion_pct||0)+"%";
    $("#acceptedCount").textContent=o.accepted||0;$("#rejectedCount").textContent=o.rejected||0;
    $("#inconclusiveCount").textContent=o.inconclusive||0;$("#plannedCount").textContent=(o.planned||0)+(o.running||0);
    $("#areaGrid").innerHTML=(o.areas||[]).map(area=>{
      const pct=area.target?Math.min(100,area.created/area.target*100):0;
      const executorStatus=area.executor_available?'Executor disponível':(area.executor_conditional?'Executor multiagente sob demanda':'Aguardando executor');
      const executorReason=area.executor_reason||'Esta competência ainda não pode receber evolução automática.';
      const executorProfile=area.executor_profile||'sem perfil';
      const executionMode=area.execution_mode==='agent_team'?'equipe multiagente':(area.execution_mode==='prompt'?'instruções ativas':'bloqueado');
      const executionScope=area.execution_scope||'Escopo de execução não definido.';
      const executorClass=area.executor_available?'available':(area.executor_conditional?'conditional':'blocked');
      return '<article class="area-card"><div class="area-top"><span>'+escapeHtml(area.name)+'</span><b>'+area.created+'/'+area.target+'</b></div><div class="area-track"><span style="width:'+pct+'%"></span></div><div class="area-sub">'+area.remaining+' ciclos restantes na distribuição planejada</div><div class="area-sub executor-state '+executorClass+'">'+escapeHtml(executorStatus)+' · '+escapeHtml(executorReason)+'</div><div class="area-sub">Perfil: '+escapeHtml(executorProfile)+' · Modo: '+escapeHtml(executionMode)+'</div><div class="area-sub">Escopo: '+escapeHtml(executionScope)+'</div></article>';
    }).join("")||'<div class="empty-state">Nenhuma competência definida.</div>';
    const recent=state.cycles.slice(0,5);
    $("#recentCycles").innerHTML=recent.length?recent.map(c=>'<div class="recent-row"><div><b>#'+String(c.cycle_number).padStart(4,"0")+' · '+escapeHtml(c.title)+'</b><small>'+escapeHtml(areaNames[c.area]||c.area)+'</small></div><span class="state-pill '+c.state+'">'+(stateNames[c.state]||c.state)+'</span></div>').join(""):'<div class="empty-state">Nenhum ciclo registrado ainda. Planeje o primeiro ciclo para começar.</div>';
    const baseline=o.active_baseline;
    $("#activeBaseline").innerHTML=baseline?'<b>'+escapeHtml(baseline.model_id||"Modelo não informado")+'</b><small>Commit: '+escapeHtml(baseline.commit_sha||"não informado")+'<br>Registrada em '+escapeHtml(baseline.created_at)+'<br>Métricas: '+escapeHtml(JSON.stringify(baseline.metrics))+'</small>':'<div class="empty-state">Nenhuma baseline registrada. Salve uma referência antes de comparar resultados.</div>';
  }
  function renderCycles(){
    const sf=$("#stateFilter").value,af=$("#areaFilter").value;
    const rows=state.cycles.filter(c=>(!sf||c.state===sf)&&(!af||c.area===af));
    $("#cycleCountLabel").textContent=rows.length+" ciclos listados";
    $("#cyclesTable").innerHTML=rows.length?rows.map(c=>{
      let actions='<button class="table-action" data-detail="'+c.cycle_number+'">Detalhes</button>';
      if(c.state==="planned")actions+='<button class="table-action" data-start="'+c.cycle_number+'">Iniciar</button>';
      if(c.state==="running")actions+='<button class="table-action" data-result="'+c.cycle_number+'">Registrar resultado</button>';
      const metricText=c.candidate_metrics&&Object.keys(c.candidate_metrics).length?escapeHtml(JSON.stringify(c.candidate_metrics)):"—";
      return '<tr><td><b>#'+String(c.cycle_number).padStart(4,"0")+'</b></td><td><b>'+escapeHtml(c.title)+'</b><small>'+escapeHtml(c.change_type)+'</small></td><td>'+escapeHtml(areaNames[c.area]||c.area)+'</td><td><span class="state-pill '+c.state+'">'+(stateNames[c.state]||c.state)+'</span></td><td>'+metricText+'</td><td>'+actions+'</td></tr>';
    }).join(""):'<tr><td colspan="6" class="empty-state">Nenhum ciclo corresponde aos filtros.</td></tr>';
  }
  async function openDetail(number){
    try{
      const c=(await api("/api/evolution/cycles/"+number)).cycle;
      $("#detailTitle").textContent="Ciclo #"+String(c.cycle_number).padStart(4,"0")+" · "+c.title;
      $("#detailMeta").textContent=(areaNames[c.area]||c.area)+" · "+(stateNames[c.state]||c.state)+" · "+c.change_type;
      $("#detailHypothesis").textContent=c.hypothesis;
      const metrics=Object.entries(c.candidate_metrics||{});
      $("#detailMetrics").innerHTML=metrics.length?metrics.map(pair=>'<span class="metric-chip">'+escapeHtml(pair[0])+': '+escapeHtml(pair[1])+'</span>').join(""):'<span class="muted">Sem métricas registradas.</span>';
      $("#detailEvidence").innerHTML=(c.evidence||[]).map(item=>'<li>'+escapeHtml(item)+'</li>').join("")||"<li>Sem evidências registradas.</li>";
      $("#detailSummary").textContent=c.result_summary||"Sem resumo.";
      $("#cycleDetailPanel").classList.remove("hidden");
    }catch(error){toast(error.message,true);}
  }
  async function openResult(number){
    state.selectedCycle=number;$("#resultHeading").textContent="Registrar resultado · ciclo #"+String(number).padStart(4,"0");
    $("#resultDialog").classList.remove("hidden");
    try{
      const c=(await api("/api/evolution/cycles/"+number)).cycle;
      if(c.baseline_metrics&&Object.keys(c.baseline_metrics).length)$("#resultBaseline").value=JSON.stringify(c.baseline_metrics,null,2);
      else if(state.overview&&state.overview.active_baseline)$("#resultBaseline").value=JSON.stringify(state.overview.active_baseline.metrics,null,2);
      if(c.candidate_metrics&&Object.keys(c.candidate_metrics).length)$("#resultCandidate").value=JSON.stringify(c.candidate_metrics,null,2);
    }catch(error){toast(error.message,true);}
  }
  function renderKnowledge(){
    $("#knowledgeList").innerHTML=state.knowledge.length?state.knowledge.map(k=>'<div class="knowledge-row"><b>'+escapeHtml(k.title)+'</b><small>'+escapeHtml(areaNames[k.area]||k.area)+' · '+escapeHtml(k.source)+' · '+escapeHtml(k.created_at)+'</small><p>'+escapeHtml(k.content)+'</p></div>').join(""):'<div class="empty-state">Nenhum conhecimento registrado. Conclusões de ciclos são adicionadas aqui automaticamente.</div>';
  }
  function renderGraph(){
    $("#graphList").innerHTML=state.graph.length?state.graph.slice().reverse().map(item=>'<div class="graph-row"><b>#'+String(item.cycle_number).padStart(4,"0")+'</b><span>'+escapeHtml(areaNames[item.area]||item.area)+' <small>· '+escapeHtml(stateNames[item.state]||item.state)+'</small></span><span class="graph-score">'+(item.score_pct==null?"sem score":Number(item.score_pct).toLocaleString("pt-BR")+"%")+'</span></div>').join(""):'<div class="empty-state">O EvoGraph será preenchido conforme os ciclos receberem evidências.</div>';
  }
  function renderHomeMutations(){
    const node=$("#homeMutationList");
    if(!node)return;
    const rows=state.mutations.slice(0,6);
    node.innerHTML=rows.length?rows.map(item=>{
      const label=String(item.change_type||"unknown").replace(/[_-]/g," ");
      const rate=Math.max(0,Math.min(100,Number(item.success_rate_pct)||0));
      return '<div class="mutation-row"><span class="mutation-name">'+escapeHtml(label)+'</span><div class="mutation-track-wrap"><div class="mutation-track"><span style="width:'+rate+'%"></span></div><span class="mutation-count">'+item.accepted+'/'+item.attempts+'</span></div><span class="mutation-rate">'+rate.toLocaleString("pt-BR")+'%<small>aprovação</small></span></div>';
    }).join(""):'<div class="empty-state">Os operadores aparecerão após os primeiros resultados.</div>';
  }
  function renderMutations(){
    $("#mutationGrid").innerHTML=state.mutations.length?state.mutations.map(m=>'<article class="mutation-card"><h3>'+escapeHtml(m.change_type)+'</h3><p>'+m.attempts+' tentativas · '+m.accepted+' aprovadas · '+m.rejected+' rejeitadas · '+m.inconclusive+' inconclusivas</p><div class="mutation-track"><span style="width:'+m.success_rate_pct+'%"></span></div><div class="mutation-meta"><span>Taxa de aprovação</span><b>'+m.success_rate_pct+'%</b></div></article>').join(""):'<div class="empty-state">Os operadores aparecerão depois que os primeiros resultados forem registrados.</div>';
  }
  function renderMetrics(){
    const o=state.overview||{},done=(o.accepted||0)+(o.rejected||0)+(o.inconclusive||0);
    $("#approvalRate").textContent=done?((o.accepted||0)/done*100).toLocaleString("pt-BR",{maximumFractionDigits:1})+"%":"—";
    $("#inconclusiveRate").textContent=o.inconclusive||0;
    const keys=["accuracy_pct","tool_accuracy_pct","tool_argument_accuracy_pct","factual_accuracy_pct","latency_p50_ms","latency_p95_ms","peak_memory_mib","wer_pct","cer_pct"];
    const samples=state.cycles.filter(c=>c.state==="accepted"||c.state==="rejected").map(c=>c.candidate_metrics||{});
    const rows=keys.map(key=>{const values=samples.map(x=>x[key]).filter(x=>typeof x==="number");if(!values.length)return null;return{key,avg:values.reduce((a,b)=>a+b,0)/values.length,n:values.length};}).filter(Boolean);
    $("#qualityMetrics").innerHTML=rows.length?rows.map(r=>'<div class="metric-line"><span>'+escapeHtml(r.key)+'</span><b>'+r.avg.toLocaleString("pt-BR",{maximumFractionDigits:2})+'</b><small>Média simples · '+r.n+' resultados no histórico carregado</small></div>').join(""):'<div class="empty-state">Nenhuma métrica registrada nos ciclos avaliados.</div>';
  }
  function renderBaselines(){
    $("#baselineHistory").innerHTML=state.baselines.length?state.baselines.map(b=>'<div class="knowledge-row"><b>'+escapeHtml(b.model_id||"Modelo não informado")+' '+(b.active?'<span class="state-pill accepted">Ativa</span>':'')+'</b><small>'+escapeHtml(b.created_at)+' · commit '+escapeHtml(b.commit_sha||"não informado")+'</small><p>'+escapeHtml(JSON.stringify(b.metrics))+'</p></div>').join(""):'<div class="empty-state">Nenhuma baseline salva.</div>';
  }
  async function refreshDashboard(){
    try{
      const results=await Promise.all([
        api("/api/evolution/overview"),api("/api/evolution/cycles?limit=250"),
        api("/api/evolution/knowledge?limit=100"),api("/api/evolution/baselines"),
        api("/api/evolution/mutations"),api("/api/evolution/graph?limit=60")
      ]);
      state.overview=results[0];state.cycles=results[1].cycles||[];state.knowledge=results[2].knowledge||[];
      state.baselines=results[3].baselines||[];state.mutations=results[4].mutations||[];state.graph=results[5].graph||[];
      renderOverview();renderCycles();renderKnowledge();renderGraph();renderMutations();renderHomeMutations();renderMetrics();renderBaselines();
    }catch(error){if(!/Sessão expirada/i.test(error.message))toast(error.message,true);}
  }
  async function refresh(){
    await refreshDashboard();
    await refreshRunner();
  }
  async function createNext(){
    try{const item=(await api("/api/evolution/cycles/next",{method:"POST",body:"{}"})).cycle;toast("Ciclo #"+item.cycle_number+" planejado.");await refresh();switchView("experiments");}
    catch(error){toast(error.message,true);}
  }
  async function startCycle(number){
    try{await api("/api/evolution/cycles/"+number+"/start",{method:"POST",body:"{}"});toast("Ciclo #"+number+" iniciado. Execute e registre o experimento antes de concluir.");await refresh();}
    catch(error){toast(error.message,true);}
  }
  async function submitCycle(event){
    event.preventDefault();
    try{
      const body={area:$("#cycleArea").value,title:$("#cycleTitle").value,hypothesis:$("#cycleHypothesis").value,change_type:$("#cycleType").value||null};
      const item=(await api("/api/evolution/cycles",{method:"POST",body:JSON.stringify(body)})).cycle;
      $("#cycleForm").reset();$("#cycleFormPanel").classList.add("hidden");toast("Ciclo #"+item.cycle_number+" criado.");await refresh();
    }catch(error){toast(error.message,true);}
  }
  async function submitResult(event){
    event.preventDefault();
    try{
      const baseline=JSON.parse($("#resultBaseline").value),candidate=JSON.parse($("#resultCandidate").value);
      const evidence=$("#resultEvidence").value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean).slice(0,8);
      const body={decision:$("#resultDecision").value,baseline_metrics:baseline,candidate_metrics:candidate,summary:$("#resultSummary").value,evidence:evidence};
      const result=(await api("/api/evolution/cycles/"+state.selectedCycle+"/result",{method:"POST",body:JSON.stringify(body)})).cycle;
      $("#resultDialog").classList.add("hidden");toast("Resultado registrado: "+(stateNames[result.state]||result.state)+".",result.state==="rejected");
      $("#resultForm").reset();await refresh();await openDetail(state.selectedCycle);
    }catch(error){toast(error instanceof SyntaxError?"JSON inválido. Confira as caixas de métricas.":error.message,true);}
  }
  async function submitKnowledge(event){
    event.preventDefault();
    try{await api("/api/evolution/knowledge",{method:"POST",body:JSON.stringify({area:$("#knowledgeArea").value,title:$("#knowledgeTitle").value,content:$("#knowledgeContent").value})});$("#knowledgeForm").reset();toast("Aprendizado registrado.");await refresh();}
    catch(error){toast(error.message,true);}
  }
  async function submitBaseline(event){
    event.preventDefault();
    try{
      const metrics=JSON.parse($("#baselineMetrics").value);
      const environment=$("#baselineEnvironment").value.trim()?JSON.parse($("#baselineEnvironment").value):{};
      await api("/api/evolution/baselines",{method:"POST",body:JSON.stringify({model_id:$("#baselineModel").value,commit_sha:$("#baselineCommit").value,metrics:metrics,environment:environment,note:$("#baselineNote").value})});
      toast("Baseline salva e definida como ativa.");await refresh();
    }catch(error){toast(error instanceof SyntaxError?"JSON inválido na baseline ou no ambiente.":error.message,true);}
  }
  document.addEventListener("click",event=>{
    const nav=event.target.closest("[data-view]");if(nav){switchView(nav.dataset.view);return;}
    const goto=event.target.closest("[data-goto]");if(goto){switchView(goto.dataset.goto);return;}
    const start=event.target.closest("[data-start]");if(start){startCycle(Number(start.dataset.start));return;}
    const result=event.target.closest("[data-result]");if(result){openResult(Number(result.dataset.result));return;}
    const detail=event.target.closest("[data-detail]");if(detail){openDetail(Number(detail.dataset.detail));return;}
  });
  document.addEventListener("submit",event=>{
    if(event.target.id==="cycleForm")submitCycle(event);
    if(event.target.id==="resultForm")submitResult(event);
    if(event.target.id==="knowledgeForm")submitKnowledge(event);
    if(event.target.id==="baselineForm")submitBaseline(event);
  });
  $("#refreshButton").addEventListener("click",refresh);$("#nextCycleButton").addEventListener("click",createNext);
  $("#runAutonomousButton").addEventListener("click",startAutonomous);$("#stopAutonomousButton").addEventListener("click",stopAutonomous);
  $("#refreshEvolutionDiagnostics").addEventListener("click",()=>refreshDiagnostics(true).catch(()=>{}));
  $("#runnerUseAgents").addEventListener("change",()=>{renderRunner();});
  $("#newCycleButton").addEventListener("click",()=>$("#cycleFormPanel").classList.remove("hidden"));
  $("#closeCycleForm").addEventListener("click",()=>$("#cycleFormPanel").classList.add("hidden"));
  $("#cancelCycleForm").addEventListener("click",()=>$("#cycleFormPanel").classList.add("hidden"));
  $("#stateFilter").addEventListener("change",renderCycles);$("#areaFilter").addEventListener("change",renderCycles);
  $("#closeDetail").addEventListener("click",()=>$("#cycleDetailPanel").classList.add("hidden"));
  $("#closeResult").addEventListener("click",()=>$("#resultDialog").classList.add("hidden"));
  $("#cancelResult").addEventListener("click",()=>$("#resultDialog").classList.add("hidden"));
  populateAreas();
  $("#loginForm").addEventListener("submit",login);
  api("/api/status").then(()=>{showApp();return refresh();}).catch(()=>showLogin());
  window.setInterval(()=>{if(!$("#app").classList.contains("hidden"))refreshRunner();},5000);
})();