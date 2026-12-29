static const unsigned char data[] = {
#embed "data.txt"
};

int main(void) {
    return data[0];
}
