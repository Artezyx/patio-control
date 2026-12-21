const tag=document.querySelector('#tag')
document.querySelectorAll('.label').forEach(button=>{
  button.onclick=()=>{
    tag.querySelector('h2').textContent=button.dataset.title
    tag.querySelector('strong').textContent=button.dataset.lot
    const img=tag.querySelector('img')
    document.querySelector('#printTag').disabled=true
    img.onload=()=>document.querySelector('#printTag').disabled=false
    img.src='/barcode/'+button.dataset.lot+'.svg'
    tag.showModal()
  }
})
document.querySelector('#cancel').onclick=()=>tag.close()
document.querySelector('#printTag').onclick=()=>window.print()
document.querySelector('#print').onclick=()=>window.print()
