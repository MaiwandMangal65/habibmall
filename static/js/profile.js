document.addEventListener('click', function (event) {
	var toggle = event.target.closest('[data-password-toggle]');
	if (!toggle) {
		return;
	}

	var input = document.getElementById(toggle.dataset.target);
	if (!input || input.tagName !== 'INPUT') {
		return;
	}

	var passwordIsHidden = input.type === 'password';
	input.type = passwordIsHidden ? 'text' : 'password';
	toggle.textContent = passwordIsHidden ? 'Hide' : 'Show';
	toggle.setAttribute('aria-label', (passwordIsHidden ? 'Hide ' : 'Show ') + toggle.dataset.label);
	toggle.setAttribute('aria-pressed', String(passwordIsHidden));
});
