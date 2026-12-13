/* File: nokia5110_demo.c
 *
 * Nokia 5110 (PCD8544, 84x48 monochrome LCD) on SPI1 plus two GPIO pins.
 *
 *   GPIOB[0] = MOSI  -> DIN  (Tang Nano 9K pin 51)
 *   GPIOB[1] = SCK   -> CLK  (Tang Nano 9K pin 53)
 *   GPIOB[2] = CS    -> CE   (Tang Nano 9K pin 49)
 *   GPIOB[4] = GPIO  -> DC   (Tang Nano 9K pin 63)
 *   GPIOB[5] = GPIO  -> RST  (Tang Nano 9K pin 57)
 *   3V3 -> VCC, GND -> GND; BL is the backlight (optional, see the module)
 *
 * MISO (pin 48) is not used, the display is write-only. The display is a
 * 3.3 V part. If the screen stays blank or looks washed out, change LCD_VOP
 * (the contrast, 0x80 | 0..0x7F; typical values are 0xB1 to 0xBF).
 *
 * The program draws into a RAM frame buffer and sends it to the display. The
 * progress is printed on UART0 (USB serial, 115200 baud) and LED0 (active-low)
 * is turned on when every SPI transfer completed.
 */

#include <stdint.h>
#include "peripherals.h"

#define SYS_CLK_HZ      9000000UL
#define TICKS_PER_MS    (SYS_CLK_HZ / 1000UL)
#define TICKS_PER_US    (SYS_CLK_HZ / 1000000UL)
#define TIMEOUT_TICKS   (10UL * TICKS_PER_MS)

#define FUNC_SPI        0x3u

#define SPI_CTRL_EN     (1u << 0)       /* mode 0: CPOL = 0, CPHA = 0 */
#define SPI_ST_BUSY     (1u << 0)
#define SPI_ST_TX_FULL  (1u << 1)
#define SPI_ST_RX_EMPTY (1u << 4)

#define SPI_PRESCALER   4u              /* SCK = clk / (2 * (prescaler + 1)) = 900 kHz */
#define SPI_CS_SLAVE2   0xBu            /* chip selects are active-low, slave 2 = GPIOB[2] */
#define SPI_CS_NONE     0xFu

#define PIN_DC          (1u << 4)
#define PIN_RST         (1u << 5)

#define LCD_WIDTH       84u
#define LCD_HEIGHT      48u
#define LCD_VOP         0xB8u           /* 0x80 | Vop */

static uint8_t fb[LCD_WIDTH * LCD_HEIGHT / 8];
static int failures;


/* --------------------------------------------------------------------------
 * Helpers
 * -------------------------------------------------------------------------- */

static void uart_putc(char c)
{
    while (!(*UART_TX_STATUS_ADDRESS & (1u << UART_TX_STATUS_IDX_EMPTY)))
        ;
    *UART_BUFFER_ADDRESS = (uint8_t)c;
}

static void uart_puts(const char *s)
{
    while (*s)
        uart_putc(*s++);
}

static uint64_t timer_get(void)
{
    uint32_t hi1, lo, hi2;

    do {
        hi1 = *TIMER_MTIMEH_ADDRESS;
        lo  = *TIMER_MTIME_ADDRESS;
        hi2 = *TIMER_MTIMEH_ADDRESS;
    } while (hi1 != hi2);

    return ((uint64_t)hi2 << 32) | lo;
}

static void delay_us(uint32_t us)
{
    uint64_t start = timer_get();

    while ((timer_get() - start) < (us * TICKS_PER_US))
        ;
}

static void delay_ms(uint32_t ms)
{
    delay_us(ms * 1000u);
}

static int timed_out(uint64_t start)
{
    return (timer_get() - start) > TIMEOUT_TICKS;
}


/* --------------------------------------------------------------------------
 * SPI and display
 * -------------------------------------------------------------------------- */

static int spi_wait_idle(void)
{
    uint64_t start = timer_get();

    while (*SPI_STATUS_ADDRESS & SPI_ST_BUSY) {
        if (timed_out(start))
            return 0;
    }

    return 1;
}

/* Shift one byte out and discard the byte shifted in. Returns 0 on timeout. */
static int spi_send(uint8_t tx)
{
    uint64_t start = timer_get();

    while (*SPI_STATUS_ADDRESS & SPI_ST_TX_FULL) {
        if (timed_out(start))
            return 0;
    }

    *SPI_DATA_ADDRESS = tx;

    start = timer_get();
    while (*SPI_STATUS_ADDRESS & SPI_ST_RX_EMPTY) {
        if (timed_out(start))
            return 0;
    }

    (void)*SPI_DATA_ADDRESS;
    return 1;
}

/* DC low = command, high = data. DC must stay stable until the byte is out. */
static void lcd_byte(int is_data, uint8_t b)
{
    int ok = spi_wait_idle();

    if (is_data)
        *GPIOB_OUTPUT_ADDRESS |= PIN_DC;
    else
        *GPIOB_OUTPUT_ADDRESS &= ~PIN_DC;

    *SPI_CS_ADDRESS = SPI_CS_SLAVE2;
    ok = spi_send(b) && ok;
    ok = spi_wait_idle() && ok;
    *SPI_CS_ADDRESS = SPI_CS_NONE;

    if (!ok)
        failures++;
}

static void lcd_cmd(uint8_t c)
{
    lcd_byte(0, c);
}

static void lcd_init(void)
{
    /* Reset pulse */
    *GPIOB_OUTPUT_ADDRESS &= ~PIN_RST;
    delay_ms(20);
    *GPIOB_OUTPUT_ADDRESS |= PIN_RST;
    delay_ms(20);

    lcd_cmd(0x21);                  /* function set: extended instruction set */
    lcd_cmd((uint8_t)LCD_VOP);      /* contrast */
    lcd_cmd(0x04);                  /* temperature coefficient */
    lcd_cmd(0x14);                  /* bias 1:48 */
    lcd_cmd(0x20);                  /* function set: basic instruction set, horizontal addressing */
    lcd_cmd(0x0C);                  /* normal display mode */
}

static void lcd_update(void)
{
    unsigned i;

    lcd_cmd(0x80);                  /* X = 0 */
    lcd_cmd(0x40);                  /* Y = 0 */

    for (i = 0; i < sizeof(fb); i++)
        lcd_byte(1, fb[i]);
}


/* --------------------------------------------------------------------------
 * Frame buffer: one byte covers 8 vertical pixels, bit 0 on top
 * -------------------------------------------------------------------------- */

/* Classic 5x7 font, ASCII 0x20 to 0x7E, one byte per column, bit 0 on top */
static const uint8_t font5x7[][5] = {
    {0x00,0x00,0x00,0x00,0x00}, {0x00,0x00,0x5f,0x00,0x00}, {0x00,0x07,0x00,0x07,0x00}, {0x14,0x7f,0x14,0x7f,0x14},
    {0x24,0x2a,0x7f,0x2a,0x12}, {0x23,0x13,0x08,0x64,0x62}, {0x36,0x49,0x55,0x22,0x50}, {0x00,0x05,0x03,0x00,0x00},
    {0x00,0x1c,0x22,0x41,0x00}, {0x00,0x41,0x22,0x1c,0x00}, {0x14,0x08,0x3e,0x08,0x14}, {0x08,0x08,0x3e,0x08,0x08},
    {0x00,0x50,0x30,0x00,0x00}, {0x08,0x08,0x08,0x08,0x08}, {0x00,0x60,0x60,0x00,0x00}, {0x20,0x10,0x08,0x04,0x02},
    {0x3e,0x51,0x49,0x45,0x3e}, {0x00,0x42,0x7f,0x40,0x00}, {0x42,0x61,0x51,0x49,0x46}, {0x21,0x41,0x45,0x4b,0x31},
    {0x18,0x14,0x12,0x7f,0x10}, {0x27,0x45,0x45,0x45,0x39}, {0x3c,0x4a,0x49,0x49,0x30}, {0x01,0x71,0x09,0x05,0x03},
    {0x36,0x49,0x49,0x49,0x36}, {0x06,0x49,0x49,0x29,0x1e}, {0x00,0x36,0x36,0x00,0x00}, {0x00,0x56,0x36,0x00,0x00},
    {0x08,0x14,0x22,0x41,0x00}, {0x14,0x14,0x14,0x14,0x14}, {0x00,0x41,0x22,0x14,0x08}, {0x02,0x01,0x51,0x09,0x06},
    {0x32,0x49,0x79,0x41,0x3e}, {0x7e,0x11,0x11,0x11,0x7e}, {0x7f,0x49,0x49,0x49,0x36}, {0x3e,0x41,0x41,0x41,0x22},
    {0x7f,0x41,0x41,0x22,0x1c}, {0x7f,0x49,0x49,0x49,0x41}, {0x7f,0x09,0x09,0x09,0x01}, {0x3e,0x41,0x49,0x49,0x7a},
    {0x7f,0x08,0x08,0x08,0x7f}, {0x00,0x41,0x7f,0x41,0x00}, {0x20,0x40,0x41,0x3f,0x01}, {0x7f,0x08,0x14,0x22,0x41},
    {0x7f,0x40,0x40,0x40,0x40}, {0x7f,0x02,0x0c,0x02,0x7f}, {0x7f,0x04,0x08,0x10,0x7f}, {0x3e,0x41,0x41,0x41,0x3e},
    {0x7f,0x09,0x09,0x09,0x06}, {0x3e,0x41,0x51,0x21,0x5e}, {0x7f,0x09,0x19,0x29,0x46}, {0x46,0x49,0x49,0x49,0x31},
    {0x01,0x01,0x7f,0x01,0x01}, {0x3f,0x40,0x40,0x40,0x3f}, {0x1f,0x20,0x40,0x20,0x1f}, {0x3f,0x40,0x38,0x40,0x3f},
    {0x63,0x14,0x08,0x14,0x63}, {0x07,0x08,0x70,0x08,0x07}, {0x61,0x51,0x49,0x45,0x43}, {0x00,0x7f,0x41,0x41,0x00},
    {0x02,0x04,0x08,0x10,0x20}, {0x00,0x41,0x41,0x7f,0x00}, {0x04,0x02,0x01,0x02,0x04}, {0x40,0x40,0x40,0x40,0x40},
    {0x00,0x01,0x02,0x04,0x00}, {0x20,0x54,0x54,0x54,0x78}, {0x7f,0x48,0x44,0x44,0x38}, {0x38,0x44,0x44,0x44,0x20},
    {0x38,0x44,0x44,0x48,0x7f}, {0x38,0x54,0x54,0x54,0x18}, {0x08,0x7e,0x09,0x01,0x02}, {0x0c,0x52,0x52,0x52,0x3e},
    {0x7f,0x08,0x04,0x04,0x78}, {0x00,0x44,0x7d,0x40,0x00}, {0x20,0x40,0x44,0x3d,0x00}, {0x7f,0x10,0x28,0x44,0x00},
    {0x00,0x41,0x7f,0x40,0x00}, {0x7c,0x04,0x18,0x04,0x78}, {0x7c,0x08,0x04,0x04,0x78}, {0x38,0x44,0x44,0x44,0x38},
    {0x7c,0x14,0x14,0x14,0x08}, {0x08,0x14,0x14,0x18,0x7c}, {0x7c,0x08,0x04,0x04,0x08}, {0x48,0x54,0x54,0x54,0x20},
    {0x04,0x3f,0x44,0x40,0x20}, {0x3c,0x40,0x40,0x20,0x7c}, {0x1c,0x20,0x40,0x20,0x1c}, {0x3c,0x40,0x30,0x40,0x3c},
    {0x44,0x28,0x10,0x28,0x44}, {0x0c,0x50,0x50,0x50,0x3c}, {0x44,0x64,0x54,0x4c,0x44}, {0x00,0x08,0x36,0x41,0x00},
    {0x00,0x00,0x7f,0x00,0x00}, {0x00,0x41,0x36,0x08,0x00}, {0x10,0x08,0x08,0x10,0x08}
};

static void fb_clear(void)
{
    unsigned i;

    for (i = 0; i < sizeof(fb); i++)
        fb[i] = 0;
}

static void fb_pixel(unsigned x, unsigned y)
{
    if (x < LCD_WIDTH && y < LCD_HEIGHT)
        fb[(y >> 3) * LCD_WIDTH + x] |= (uint8_t)(1u << (y & 7u));
}

static void fb_rect(unsigned x0, unsigned y0, unsigned x1, unsigned y1, int fill)
{
    unsigned x, y;

    for (y = y0; y <= y1; y++) {
        for (x = x0; x <= x1; x++) {
            if (fill || x == x0 || x == x1 || y == y0 || y == y1)
                fb_pixel(x, y);
        }
    }
}

/* 6 pixels per character (5 wide plus 1 gap), 7 pixels tall */
static void fb_text(unsigned x, unsigned y, const char *s)
{
    for (; *s; s++, x += 6) {
        unsigned col, row;
        unsigned c = (unsigned char)*s;

        if (c < 0x20u || c > 0x7Eu)
            c = '?';

        for (col = 0; col < 5; col++) {
            uint8_t bits = font5x7[c - 0x20u][col];

            for (row = 0; row < 7; row++) {
                if (bits & (1u << row))
                    fb_pixel(x + col, y + row);
            }
        }
    }
}


/* --------------------------------------------------------------------------
 * Demo
 * -------------------------------------------------------------------------- */

int main(void)
{
    failures = 0;

    uart_puts("\r\nNOKIA 5110 DEMO\r\n");
    uart_puts("SPI1: DIN pin 51, CLK pin 53, CE pin 49; DC pin 63, RST pin 57\r\n");

    /* GPIOB[3:0] -> SPI1 (MOSI, SCK, CS, MISO) */
    *GPIOB_FUNC0_ADDRESS = (FUNC_SPI << 0) | (FUNC_SPI << 4)
                         | (FUNC_SPI << 8) | (FUNC_SPI << 12);

    /* GPIOB[5:4] -> plain GPIO outputs for DC and RST (FUNC1 0 = GPIO, MODE 01 = push-pull) */
    *GPIOB_FUNC1_ADDRESS = *GPIOB_FUNC1_ADDRESS & ~0x00FFu;
    *GPIOB_MODE_ADDRESS  = (*GPIOB_MODE_ADDRESS & ~0x0F00u) | 0x0500u;
    *GPIOB_OUTPUT_ADDRESS = (*GPIOB_OUTPUT_ADDRESS & ~PIN_DC) | PIN_RST;

    *SPI_CS_ADDRESS        = SPI_CS_NONE;
    *SPI_PRESCALER_ADDRESS = SPI_PRESCALER;
    *SPI_CTRL_ADDRESS      = SPI_CTRL_EN;
    delay_us(10);

    uart_puts("Initialising display\r\n");
    lcd_init();

    uart_puts("Drawing\r\n");
    fb_clear();
    fb_rect(0, 0, LCD_WIDTH - 1, LCD_HEIGHT - 1, 0);
    fb_text(4, 4, "SWADHEEN SoC");
    fb_text(4, 15, "Tang Nano 9K");
    fb_text(4, 26, "SPI PCD8544");
    fb_rect(4, 37, 79, 43, 0);
    fb_rect(6, 39, 50, 41, 1);
    lcd_update();

    if (failures) {
        uart_puts("RESULT: FAIL, an SPI transfer timed out\r\n");
        *LEDS_ADDRESS = (uint16_t)~0x20u;
    } else {
        uart_puts("RESULT: PASS, all SPI transfers completed\r\n");
        *LEDS_ADDRESS = (uint16_t)~0x01u;
    }

    uart_puts("DEMO DONE\r\n");

    while (1)
        ;
}
