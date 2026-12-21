(function(){
  var toggle=document.querySelector('[data-sidebar-toggle]');
  var sidebar=document.getElementById('admin-sidebar');
  if(toggle&&sidebar){toggle.addEventListener('click',function(){
    if(window.matchMedia('(max-width:700px)').matches){sidebar.classList.toggle('open');toggle.setAttribute('aria-expanded',sidebar.classList.contains('open')?'true':'false');}
    else{document.body.classList.toggle('admin-collapsed');toggle.setAttribute('aria-expanded',document.body.classList.contains('admin-collapsed')?'false':'true');}
  });}
  document.querySelectorAll('[data-dismiss]').forEach(function(button){button.addEventListener('click',function(){button.closest('.message').remove();});});
  document.querySelectorAll('[data-confirm]').forEach(function(form){form.addEventListener('submit',function(event){if(!window.confirm(form.dataset.confirm)){event.preventDefault();}});});
})();
