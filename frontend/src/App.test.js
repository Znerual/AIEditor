import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AuthForm } from './components/Login/AuthForm';

const mockRegister = jest.fn();

jest.mock('./contexts/AuthContext', () => ({
  useAuth: () => ({ login: jest.fn(), register: mockRegister }),
}));
// Jest 27 cannot resolve the package exports of react-router-dom 7
jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }), { virtual: true });
// jsdom has no canvas
jest.mock('react-confetti', () => () => null);

test('registration offers no admin choice and sends only email and password', async () => {
  mockRegister.mockResolvedValue({ message: 'User registered successfully' });
  render(<AuthForm />);

  expect(screen.queryByRole('button', { name: /^(user|admin)$/i })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Switch to Register' }));
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@example.org' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret' } });
  fireEvent.click(screen.getByRole('button', { name: 'Register' }));

  await waitFor(() => expect(mockRegister).toHaveBeenCalledWith('a@example.org', 'secret'));
  expect(await screen.findByText('Registration Successful!')).toBeInTheDocument();
});
