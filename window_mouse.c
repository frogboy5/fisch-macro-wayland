/* Mouse fix for the game window, loaded into the small Sway that runs Roblox (never your own).
 *
 * Inside a window, Sway gets every mouse movement twice: how far the mouse moved, and where it is.
 * While a game locks the mouse (turning the camera), Sway turns "where it is" into a movement
 * from the lock point, again and again, so the camera spins like crazy. This drops those, and
 * multiplies the real movements by the sensitivity.
 *
 * macro.py compiles this by itself: cc -shared -fPIC -O2 window_mouse.c -o window_mouse.so
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

static int from_position;       /* the next movement was made up from a position */
static double last_x, last_y, step_x, step_y;

/* The sensitivity is one float in a shared file, so it can change while the game runs. */
static double sensitivity(void) {
	static const volatile float *value;
	static int tried;
	if (!tried) {
		tried = 1;
		const char *path = getenv("FISCH_SENSITIVITY");
		int fd = path ? open(path, O_RDONLY | O_CLOEXEC) : -1;
		if (fd >= 0) {
			void *map = lseek(fd, 0, SEEK_END) >= (off_t)sizeof(float)
				? mmap(NULL, sizeof(float), PROT_READ, MAP_SHARED, fd, 0) : MAP_FAILED;
			if (map != MAP_FAILED)
				value = map;
			close(fd);
		}
	}
	double v = value ? *value : 1.0;
	return v > 0.0 && v <= 20.0 ? v : 1.0;
}

void wlr_cursor_absolute_to_layout_coords(void *cursor, void *device, double x, double y,
		double *lx, double *ly) {
	static void (*real)(void *, void *, double, double, double *, double *);
	if (!real)
		real = dlsym(RTLD_NEXT, "wlr_cursor_absolute_to_layout_coords");
	real(cursor, device, x, y, lx, ly);
	step_x = *lx - last_x;
	step_y = *ly - last_y;
	last_x = *lx;
	last_y = *ly;
	from_position = 1;
}

void wlr_relative_pointer_manager_v1_send_relative_motion(void *manager, void *seat,
		uint64_t time, double dx, double dy, double raw_dx, double raw_dy) {
	static void (*real)(void *, void *, uint64_t, double, double, double, double);
	if (!real)
		real = dlsym(RTLD_NEXT, "wlr_relative_pointer_manager_v1_send_relative_motion");
	if (from_position) {
		from_position = 0;
		if (!getenv("FISCH_ONLY_POSITIONS"))
			return; /* the real movement comes separately */
		/* X11 desktops only send positions: use the distance from the last one */
		if (fabs(step_x) > 300 || fabs(step_y) > 300)
			return; /* the mouse came back in somewhere else */
		dx = raw_dx = step_x;
		dy = raw_dy = step_y;
	}
	double s = sensitivity();
	real(manager, seat, time, dx * s, dy * s, raw_dx * s, raw_dy * s);
}
