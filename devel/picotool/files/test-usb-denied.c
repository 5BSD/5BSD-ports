#include <libusb.h>
#include <stdlib.h>
#include <string.h>

static char mock_context;
static char mock_device;

int
libusb_init(libusb_context **ctx)
{
	*ctx = (libusb_context *)(void *)&mock_context;
	return (0);
}

void
libusb_exit(libusb_context *ctx)
{
	(void)ctx;
}

ssize_t
libusb_get_device_list(libusb_context *ctx, libusb_device ***list)
{
	(void)ctx;
	*list = calloc(2, sizeof(**list));
	if (*list == NULL)
		return (LIBUSB_ERROR_NO_MEM);
	(*list)[0] = (libusb_device *)(void *)&mock_device;
	return (1);
}

void
libusb_free_device_list(libusb_device **list, int unref)
{
	(void)unref;
	free(list);
}

uint8_t
libusb_get_bus_number(libusb_device *dev)
{
	(void)dev;
	return (4);
}

uint8_t
libusb_get_device_address(libusb_device *dev)
{
	(void)dev;
	return (7);
}

int
libusb_get_device_descriptor(libusb_device *dev,
    struct libusb_device_descriptor *desc)
{
	(void)dev;
	memset(desc, 0, sizeof(*desc));
	desc->idVendor = getenv("PICOTOOL_TEST_FOREIGN") == NULL ?
	    0x2e8a : 0x1234;
	desc->idProduct = getenv("PICOTOOL_TEST_STDIO") == NULL ?
	    0x000f : 0x0009;
	return (0);
}

int
libusb_get_active_config_descriptor(libusb_device *dev,
    struct libusb_config_descriptor **cfg)
{
	static struct libusb_config_descriptor config;

	(void)dev;
	*cfg = &config;
	return (0);
}

int
libusb_open(libusb_device *dev, libusb_device_handle **handle)
{
	(void)dev;
	*handle = NULL;
	return (LIBUSB_ERROR_ACCESS);
}
