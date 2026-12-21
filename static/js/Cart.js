
var updateBtns = document.getElementsByClassName('update-cart')

for (var i = 0; i < updateBtns.length; i++) {
	updateBtns[i].addEventListener('click', function(){
		var productId = this.dataset.product
		var action = this.dataset.action
        if (user == 'AnonymousUser'){
	        window.location.assign('/login/')
        }else{
	        updateUserOrder(productId,action)
}

	})
}
function updateUserOrder(productId, action){
		var url = '/update_item/'

		fetch(url, {
			method:'POST',
			headers:{
				'Content-Type':'application/json',
				'X-CSRFToken':csrftoken,
			}, 
			body:JSON.stringify({'productId':productId, 'action':action})
		})
		.then(async (response) => {
			var data = await response.json()
			if (!response.ok) {
				throw new Error(data.error || 'The cart could not be updated.')
			}
		    window.location.reload()
		})
		.catch((error) => {
			window.alert(error.message || 'The cart could not be updated. Please try again.')
		});
}
