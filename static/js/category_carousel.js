(() => {
	const carousels = document.querySelectorAll('[data-category-carousel]');
	const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

	carousels.forEach((carousel) => {
		const track = carousel.querySelector('[data-category-track]');
		const previous = carousel.querySelector('[data-category-previous]');
		const next = carousel.querySelector('[data-category-next]');
		if (!track || !previous || !next) return;

		const maxScroll = () => Math.max(0, track.scrollWidth - track.clientWidth);
		const updateArrows = () => {
			const maximum = maxScroll();
			const canScroll = maximum > 2 && track.scrollWidth > carousel.clientWidth + 2;
			carousel.classList.toggle('is-scrollable', canScroll);
			previous.hidden = !canScroll;
			next.hidden = !canScroll;
			previous.disabled = !canScroll || track.scrollLeft <= 2;
			next.disabled = !canScroll || track.scrollLeft >= maximum - 2;
		};
		const scrollByPage = (direction) => {
			track.scrollBy({
				left: direction * Math.max(track.clientWidth * 0.75, 180),
				behavior: reduceMotion ? 'auto' : 'smooth',
			});
		};

		previous.addEventListener('click', () => scrollByPage(-1));
		next.addEventListener('click', () => scrollByPage(1));
		track.addEventListener('scroll', updateArrows, { passive: true });
		track.addEventListener('wheel', (event) => {
			if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;
			const maximum = maxScroll();
			const canMove = event.deltaY < 0 ? track.scrollLeft > 0 : track.scrollLeft < maximum;
			if (!canMove) return;
			event.preventDefault();
			track.scrollLeft += event.deltaY;
		}, { passive: false });
		track.addEventListener('keydown', (event) => {
			if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
			event.preventDefault();
			scrollByPage(event.key === 'ArrowLeft' ? -1 : 1);
		});

		let pointerStart = 0;
		let scrollStart = 0;
		let isDragging = false;
		let dragged = false;
		track.addEventListener('pointerdown', (event) => {
			if (event.pointerType !== 'mouse' || event.button !== 0) return;
			isDragging = true;
			dragged = false;
			pointerStart = event.clientX;
			scrollStart = track.scrollLeft;
		});
		window.addEventListener('pointermove', (event) => {
			if (!isDragging) return;
			const distance = event.clientX - pointerStart;
			if (Math.abs(distance) > 4) {
				dragged = true;
				track.classList.add('is-dragging');
				track.scrollLeft = scrollStart - distance;
			}
		});
		const finishDragging = () => {
			isDragging = false;
			track.classList.remove('is-dragging');
			window.setTimeout(() => { dragged = false; }, 0);
		};
		window.addEventListener('pointerup', finishDragging);
		window.addEventListener('pointercancel', finishDragging);
		track.addEventListener('click', (event) => {
			if (!dragged) return;
			event.preventDefault();
			event.stopPropagation();
			dragged = false;
		}, true);

		if ('ResizeObserver' in window) {
			new ResizeObserver(updateArrows).observe(track);
		} else {
			window.addEventListener('resize', updateArrows);
		}
		updateArrows();
	});
})();
