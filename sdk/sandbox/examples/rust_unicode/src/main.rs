use unicode_normalization::UnicodeNormalization;

fn main() {
    let text = std::env::args().nth(1).expect("pass text to normalize");
    print!("{}", text.nfc().collect::<String>());
}
