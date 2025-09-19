# MAKEL T715 Meter Reader

A Python library and command-line tools for reading data from MAKEL T715 electric meters using the IEC 62056-21 protocol (Mode C) over serial communication.

## Features

- **Multiple Output Formats**: Support for basic text output, cleaned JSON, and compact JSON formats
- **Serial Communication**: Full IEC 62056-21 Mode C protocol implementation
- **RS485 Support**: Optional RTS control for USB-RS485 converters
- **OBIS Code Parsing**: Automatic parsing and mapping of standard OBIS codes to meaningful names
- **Flexible Speed Negotiation**: Auto-detection of meter communication speed (300-19200 baud)
- **Error Handling**: Robust error handling and connection recovery
- **Multiple Variants**: Different scripts optimized for various use cases

## Requirements

- Python 3.7+
- PySerial library
- Serial port access (COM port on Windows, /dev/ttyUSB* on Linux)
- MAKEL T715 electric meter with optical or RS485 interface

## Installation

1. Clone this repository:
```bash
git clone https://github.com/yourusername/makel-reader.git
cd makel-reader
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

## Usage

### Basic Usage

**Simple text output:**
```bash
python makel_read_basic.py --port COM4
```

**JSON output with full details:**
```bash
python makel_read_json_full.py --port COM4 --compact
```

**Clean JSON output:**
```bash
python makel_read_clean.py --port COM4 --json
```

### Common Options

- `--port PORTNAME`: Serial port (e.g., COM4 on Windows, /dev/ttyUSB0 on Linux)
- `--serial-no NUMBER`: Specific meter serial number (optional)
- `--force-code CODE`: Force specific speed code (0-6)
- `--use-rts`: Enable RTS control for RS485 converters
- `--debug`: Enable debug output
- `--compact`: Use compact JSON format (for json_full script)
- `--timeout SECONDS`: Read timeout in seconds

### Examples

**Read from Windows COM port:**
```bash
python makel_read_json_full.py --port COM4 --debug
```

**Read from Linux USB-Serial:**
```bash
python makel_read_json_full.py --port /dev/ttyUSB0
```

**Read with RS485 converter:**
```bash
python makel_read_clean.py --port COM4 --use-rts
```

**Force specific communication speed:**
```bash
python makel_read_basic.py --port COM4 --force-code 6
```

**Continuous reading (clean script):**
```bash
python makel_read_clean.py --port COM4 --every 60 --json
```

## Output Formats

### Basic Output
The `makel_read_basic.py` script provides simple text output showing the meter identification and raw OBIS data dump.

### JSON Output
The JSON scripts parse OBIS codes into meaningful field names:

- `total_active_energy_kWh`: Total active energy consumption
- `t1_kWh`, `t2_kWh`, `t3_kWh`, `t4_kWh`: Tariff period energy values
- `max_demand_import_kW`: Maximum demand
- `V_L1`, `V_L2`, `V_L3`: Phase voltages
- `I_L1`, `I_L2`, `I_L3`: Phase currents
- `frequency_Hz`: Line frequency
- `firmware`: Meter firmware version
- `clock_date`, `clock_time`: Meter internal clock

### Compact Format
The compact format groups related data:
- `tariff_periods`: Array of tariff period data
- `max_demand_periods`: Historical maximum demand data

## Script Variants

| Script | Description | Best For |
|--------|-------------|----------|
| `makel_read_basic.py` | Simple text output | Quick testing, debugging |
| `makel_read_clean.py` | Clean JSON with continuous reading | Production monitoring |
| `makel_read_json.py` | Standard JSON output | Basic automation |
| `makel_read_json2.py` | JSON with enhanced error handling | Reliable data collection |
| `makel_read_json_full.py` | Full-featured JSON with compact mode | Complete data analysis |

## Communication Protocol

This library implements the IEC 62056-21 Mode C protocol:

1. **Identification**: Send `/?!` at 300 baud
2. **Speed Negotiation**: Parse meter response for speed code
3. **Acknowledgment**: Send ACK with desired speed code
4. **Data Reading**: Switch to higher speed and read OBIS data
5. **Parsing**: Convert OBIS codes to structured data

## Troubleshooting

### Common Issues

**"Kimlik alınamadı" (Identity not received):**
- Check physical connection to meter
- Verify correct COM port
- Try `--use-rts` for RS485 converters
- Ensure meter is in correct mode

**Timeout errors:**
- Increase timeout with `--timeout 10`
- Check cable quality
- Verify meter compatibility

**Permission errors on Linux:**
- Add user to dialout group: `sudo usermod -a -G dialout $USER`
- Or run with sudo (not recommended)

### Debug Mode

Enable debug output to see communication details:
```bash
python makel_read_json_full.py --port COM4 --debug
```

This shows:
- Baud rate negotiations
- Raw data transmission
- Protocol handshake steps
- Error details

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- Based on IEC 62056-21 standard for meter communication
- Developed for MAKEL T715 electric meters
- Supports various USB-Serial and RS485 converters

## Disclaimer

This software is provided as-is for educational and monitoring purposes. Always ensure compliance with local regulations when connecting to electric meters. The authors are not responsible for any damage or regulatory violations resulting from the use of this software.