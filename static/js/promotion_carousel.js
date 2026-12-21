(() => {
	const carousel = document.querySelector('[data-promo-carousel]');
	if (!carousel) return;

	const slides = Array.from(carousel.querySelectorAll('[data-promo-slide]'));
	const dots = Array.from(carousel.querySelectorAll('[data-promo-go]'));
	const previous = carousel.querySelector('[data-promo-previous]');
	const next = carousel.querySelector('[data-promo-next]');
	if (slides.length < 2 || !previous || !next) return;

	const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
	let current = 0;
	let rotationTimer = null;
	const showSlide = (index) => {
		current = (index + slides.length) % slides.length;
		slides.forEach((slide, slideIndex) => {
			const active = slideIndex === current;
			slide.classList.toggle('is-active', active);
			slide.setAttribute('aria-hidden', String(!active));
		});
		dots.forEach((dot, dotIndex) => {
			const active = dotIndex === current;
			dot.classList.toggle('is-active', active);
			dot.setAttribute('aria-current', String(active));
		});
	};
	const stopRotation = () => {
		if (rotationTimer === null) return;
		window.clearInterval(rotationTimer);
		rotationTimer = null;
	};
	const startRotation = () => {
		if (reduceMotion || rotationTimer !== null || document.hidden || carousel.matches(':hover') || carousel.contains(document.activeElement)) return;
		rotationTimer = window.setInterval(() => showSlide(current + 1), 6500);
	};

	previous.addEventListener('click', () => showSlide(current - 1));
	next.addEventListener('click', () => showSlide(current + 1));
	dots.forEach((dot) => {
		dot.addEventListener('click', () => showSlide(Number(dot.dataset.promoGo)));
	});
	carousel.addEventListener('keydown', (event) => {
		if (event.key === 'ArrowLeft') {
			event.preventDefault();
			showSlide(current - 1);
		} else if (event.key === 'ArrowRight') {
			event.preventDefault();
			showSlide(current + 1);
		}
	});
	carousel.addEventListener('mouseenter', stopRotation);
	carousel.addEventListener('mouseleave', startRotation);
	carousel.addEventListener('focusin', stopRotation);
	carousel.addEventListener('focusout', (event) => {
		if (!carousel.contains(event.relatedTarget)) startRotation();
	});
	document.addEventListener('visibilitychange', () => {
		if (document.hidden) stopRotation();
		else startRotation();
	});
	startRotation();
})();
