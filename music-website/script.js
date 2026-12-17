const tracks = [
  {title:"Dreams in Motion",artist:"Fenix Sessions",mood:"Chill",duration:"5:03",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3",color:"linear-gradient(135deg,#9d79d8,#30274f)"},
  {title:"Midnight Drive",artist:"The Night Collective",mood:"Energy",duration:"5:01",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3",color:"linear-gradient(135deg,#e18b68,#663d59)"},
  {title:"Blue Horizon",artist:"Ocean Avenue",mood:"Chill",duration:"5:04",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-3.mp3",color:"linear-gradient(135deg,#69a9c8,#263b6a)"},
  {title:"Focus Flow",artist:"Ambient Works",mood:"Focus",duration:"5:02",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-4.mp3",color:"linear-gradient(135deg,#70b5a0,#24564f)"},
  {title:"Electric Skies",artist:"Nova Pulse",mood:"Energy",duration:"5:05",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-5.mp3",color:"linear-gradient(135deg,#e4a45f,#713d3d)"},
  {title:"Soft Lights",artist:"Afterglow",mood:"Focus",duration:"5:00",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-6.mp3",color:"linear-gradient(135deg,#9e9bd5,#444b77)"}
];
const audio=document.getElementById("audio"), list=document.getElementById("trackList");
let current=-1, filtered=[...tracks], shuffle=false, repeat=false, liked=new Set();
const $=id=>document.getElementById(id);
function render(items=filtered){
  list.innerHTML="";
  $("trackCount").textContent=items.length+" tracks";
  if(!items.length){list.innerHTML='<div class="empty-state">No tracks found. Try another search.</div>';return;}
  items.forEach((t,i)=>{
    const real=tracks.indexOf(t),row=document.createElement("div");
    row.className="track-row"+(real===current?" playing":"");
    row.innerHTML='<span class="track-number">'+String(i+1).padStart(2,"0")+'</span><span class="track-cover" style="background:'+t.color+'">♫</span><span class="track-info"><b></b><small></small></span><span class="track-mood">'+t.mood+'</span><button class="row-play" aria-label="Play track">'+(real===current&&!audio.paused?"Ⅱ":"▶")+'</button>';
    row.querySelector(".track-info b").textContent=t.title;
    row.querySelector(".track-info small").textContent=t.artist;
    row.addEventListener("click",()=>playTrack(real));
    list.appendChild(row);
  });
}
function playTrack(index){
  if(index<0||index>=tracks.length)return;
  current=index;const t=tracks[current];audio.src=t.url;audio.play().then(()=>{}).catch(()=>{alert("This audio source could not be played. Check your internet connection or replace its URL with a working, authorized MP3 link.");});
  $("currentTitle").textContent=t.title;$("currentArtist").textContent=t.artist;$("currentCover").style.background=t.color;$("playButton").textContent="Ⅱ";$("likeButton").textContent=liked.has(current)?"♥":"♡";render();
}
function togglePlay(){if(current<0){playTrack(0);return;}if(audio.paused){audio.play().catch(()=>{});$("playButton").textContent="Ⅱ";}else{audio.pause();$("playButton").textContent="▶";}render();}
function next(){if(!tracks.length)return;let n;if(shuffle){n=Math.floor(Math.random()*tracks.length);}else{n=(current+1)%tracks.length;}playTrack(n);}
function previous(){if(audio.currentTime>3){audio.currentTime=0;return;}playTrack((current-1+tracks.length)%tracks.length);}
function time(s){if(!Number.isFinite(s))return"0:00";return Math.floor(s/60)+":"+String(Math.floor(s%60)).padStart(2,"0");}
$("playButton").addEventListener("click",togglePlay);$("nextButton").addEventListener("click",next);$("prevButton").addEventListener("click",previous);
$("shuffleButton").addEventListener("click",()=>{shuffle=!shuffle;$("shuffleButton").style.color=shuffle?"#c4b5fd":"";});
$("repeatButton").addEventListener("click",()=>{repeat=!repeat;$("repeatButton").style.color=repeat?"#c4b5fd":"";});
$("likeButton").addEventListener("click",()=>{if(current<0)return;liked.has(current)?liked.delete(current):liked.add(current);$("likeButton").textContent=liked.has(current)?"♥":"♡";});
$("volume").addEventListener("input",e=>audio.volume=Number(e.target.value));audio.volume=.75;
audio.addEventListener("timeupdate",()=>{if(audio.duration){$("progress").value=audio.currentTime/audio.duration*100;$("currentTime").textContent=time(audio.currentTime);$("duration").textContent=time(audio.duration);}});
$("progress").addEventListener("input",e=>{if(audio.duration)audio.currentTime=Number(e.target.value)/100*audio.duration;});
audio.addEventListener("ended",()=>{if(repeat){audio.currentTime=0;audio.play();}else next();});
$("searchInput").addEventListener("input",e=>{const q=e.target.value.toLowerCase();filtered=tracks.filter(t=>(t.title+" "+t.artist+" "+t.mood).toLowerCase().includes(q));render();});
document.querySelectorAll("[data-mood]").forEach(btn=>btn.addEventListener("click",()=>{const mood=btn.dataset.mood;filtered=mood==="All"?[...tracks]:tracks.filter(t=>t.mood===mood);$("searchInput").value="";render();document.querySelector("#library").scrollIntoView({behavior:"smooth"});}));
$("featuredPlay").addEventListener("click",()=>playTrack(0));
$("newPlaylist").addEventListener("click",()=>{const name=prompt("Enter playlist name:");if(name&&name.trim()){const a=document.createElement("a");a.href="#library";a.textContent="♫ "+name.trim();$("playlistList").appendChild(a);}});
render();